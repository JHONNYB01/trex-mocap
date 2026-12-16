import AVFoundation
import CoreMotion
import UIKit
import simd

/// Ultima immagine arrivata dalla fotocamera (scritta dalla coda video, letta dal main).
final class UltimoFotogramma: @unchecked Sendable {
    private let blocco = NSLock()
    private var buffer: CVPixelBuffer?
    func metti(_ b: CVPixelBuffer) { blocco.lock(); buffer = b; blocco.unlock() }
    func prendi() -> CVPixelBuffer? { blocco.lock(); defer { blocco.unlock() }; return buffer }
}

@MainActor
final class Cattura: NSObject, ObservableObject {
    enum Fase: Equatable {
        case avvio, pronto, scatto, unione(Double), finito(URL), errore(String)
    }

    @Published var fase: Fase = .avvio
    @Published var orientamento = simd_quatf(ix: 0, iy: 0, iz: 0, r: 1)
    @Published var bersagli: [SIMD3<Float>] = []
    @Published var fatti: Set<Int> = []
    @Published var fermo = false            // il telefono è abbastanza fermo per scattare
    @Published var lampo = false            // per l'effetto "scatto"

    let sessione = AVCaptureSession()
    private(set) var larghezza = 1080
    private(set) var altezza = 1920
    private(set) var fuoco: Float = 1000

    private let movimento = CMMotionManager()
    private let ultimo = UltimoFotogramma()
    private let codaVideo = DispatchQueue(label: "video")
    private var dispositivo: AVCaptureDevice?
    private var ricevitore: Ricevitore?        // tenuto qui: la fotocamera non lo trattiene
    private var scatti: [Scatto] = []
    private var dati: [UInt8] = []          // tutte le foto in un unico blocco
    private var ultimoScatto = Date.distantPast
    private var fermoDa: Date?
    private var verso: Float = 0       // < 0: quaternione usato così, > 0: invertito
    private let vibra = UIImpactFeedbackGenerator(style: .medium)

    static let larghezzaPanorama = 4096

    // MARK: avvio
    func avvia() async {
        guard await AVCaptureDevice.requestAccess(for: .video) else {
            fase = .errore("Senza fotocamera non posso fare il panorama. Attivala in Impostazioni → Foto 360.")
            return
        }
        guard let cam = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back) else {
            fase = .errore("Non trovo la fotocamera posteriore.")
            return
        }
        dispositivo = cam
        sessione.beginConfiguration()
        sessione.sessionPreset = sessione.canSetSessionPreset(.hd1920x1080) ? .hd1920x1080 : .hd1280x720
        if sessione.sessionPreset == .hd1280x720 { larghezza = 720; altezza = 1280 }
        if let input = try? AVCaptureDeviceInput(device: cam), sessione.canAddInput(input) {
            sessione.addInput(input)
        }
        let uscita = AVCaptureVideoDataOutput()
        uscita.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        uscita.alwaysDiscardsLateVideoFrames = true
        let r = Ricevitore(ultimo)
        ricevitore = r
        uscita.setSampleBufferDelegate(r, queue: codaVideo)
        if sessione.canAddOutput(uscita) { sessione.addOutput(uscita) }
        if let conn = uscita.connection(with: .video) {
            if conn.isVideoRotationAngleSupported(90) { conn.videoRotationAngle = 90 }   // immagini in verticale
            if conn.isVideoStabilizationSupported { conn.preferredVideoStabilizationMode = .off }
        }
        sessione.commitConfiguration()

        // campo visivo: videoFieldOfView è sul lato lungo del sensore (che in verticale è l'altezza)
        let campoLungo = cam.activeFormat.videoFieldOfView * .pi / 180
        fuoco = Float(altezza) / 2 / tan(campoLungo / 2)
        let campoO = 2 * atan(Float(larghezza) / 2 / fuoco) * 180 / .pi
        let campoV = 2 * atan(Float(altezza) / 2 / fuoco) * 180 / .pi
        bersagli = Geometria.bersagli(campoOrizzontale: campoO, campoVerticale: campoV)

        let s = sessione
        Task.detached { s.startRunning() }

        movimento.deviceMotionUpdateInterval = 1.0 / 30
        movimento.startDeviceMotionUpdates(using: .xArbitraryCorrectedZVertical, to: .main) { [weak self] m, _ in
            guard let self, let m else { return }
            MainActor.assumeIsolated { self.aggiorna(m) }
        }
        fase = .pronto
    }

    /// Blocca esposizione, bilanciamento del bianco e fuoco: così le foto si uniscono senza stacchi.
    func inizia() {
        if let cam = dispositivo, (try? cam.lockForConfiguration()) != nil {
            if cam.isExposureModeSupported(.locked) { cam.exposureMode = .locked }
            if cam.isWhiteBalanceModeSupported(.locked) { cam.whiteBalanceMode = .locked }
            if cam.isFocusModeSupported(.locked) { cam.focusMode = .locked }
            cam.unlockForConfiguration()
        }
        scatti = []
        dati = []
        fatti = []
        UIApplication.shared.isIdleTimerDisabled = true
        vibra.prepare()
        fase = .scatto
    }

    func ricomincia() {
        if let cam = dispositivo, (try? cam.lockForConfiguration()) != nil {
            if cam.isExposureModeSupported(.continuousAutoExposure) { cam.exposureMode = .continuousAutoExposure }
            if cam.isWhiteBalanceModeSupported(.continuousAutoWhiteBalance) { cam.whiteBalanceMode = .continuousAutoWhiteBalance }
            if cam.isFocusModeSupported(.continuousAutoFocus) { cam.focusMode = .continuousAutoFocus }
            cam.unlockForConfiguration()
        }
        scatti = []
        dati = []
        fatti = []
        fase = .pronto
    }

    // MARK: scatto automatico
    var avanti: SIMD3<Float> { orientamento.act(SIMD3(0, 0, -1)) }

    /// Il bersaglio non ancora fotografato più vicino a dove guarda il telefono.
    var prossimo: Int? {
        let a = avanti
        return bersagli.indices.filter { !fatti.contains($0) }
            .max { simd_dot(bersagli[$0], a) < simd_dot(bersagli[$1], a) }
    }

    private func aggiorna(_ m: CMDeviceMotion) {
        let q = m.attitude.quaternion
        let qa = simd_quatf(ix: Float(q.x), iy: Float(q.y), iz: Float(q.z), r: Float(q.w))
        // Verso del quaternione: lo verifico con la gravità misurata (che nel mondo punta in basso).
        // Tengo la lettura che prevede meglio la gravità, mediata nel tempo.
        let g = simd_normalize(SIMD3(Float(m.gravity.x), Float(m.gravity.y), Float(m.gravity.z)))
        let giu = SIMD3<Float>(0, 0, -1)
        let ea = simd_length(qa.inverse.act(giu) - g)
        let eb = simd_length(qa.act(giu) - g)
        verso = max(-50, min(50, verso + (ea - eb)))
        orientamento = verso > 0 ? qa.inverse : qa
        let r = m.rotationRate
        // fermo davvero: poca rotazione da almeno un quarto di secondo (foto non mosse)
        if sqrt(r.x * r.x + r.y * r.y + r.z * r.z) < 0.12 {
            if fermoDa == nil { fermoDa = Date() }
        } else {
            fermoDa = nil
        }
        fermo = fermoDa.map { Date().timeIntervalSince($0) > 0.25 } ?? false
        guard fase == .scatto, fermo, Date().timeIntervalSince(ultimoScatto) > 0.35,
              let i = prossimo else { return }
        let angolo = acos(min(1, simd_dot(bersagli[i], avanti))) * 180 / .pi
        if angolo < 4.5 { scatta(bersaglio: i) }
    }

    private func scatta(bersaglio i: Int) {
        guard let buf = ultimo.prendi() else { return }
        CVPixelBufferLockBaseAddress(buf, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(buf, .readOnly) }
        let w = CVPixelBufferGetWidth(buf), h = CVPixelBufferGetHeight(buf)
        let riga = CVPixelBufferGetBytesPerRow(buf)
        guard let base = CVPixelBufferGetBaseAddress(buf) else { return }
        let inizio = dati.count
        if dati.capacity < inizio + w * h * 4 { dati.reserveCapacity(inizio + w * h * 4 * 64) }
        dati.append(contentsOf: repeatElement(0, count: w * h * 4))
        dati.withUnsafeMutableBytes { dst in
            for y in 0..<h {
                memcpy(dst.baseAddress! + inizio + y * w * 4, base + y * riga, w * 4)
            }
        }
        if w != larghezza || h != altezza {     // per sicurezza, se il formato è diverso
            fuoco *= Float(max(w, h)) / Float(max(larghezza, altezza))
            larghezza = w; altezza = h
        }
        scatti.append(Scatto(inizio: inizio, larghezza: w, altezza: h, orientamento: orientamento, fuoco: fuoco))
        fatti.insert(i)
        ultimoScatto = Date()
        vibra.impactOccurred()
        lampo = true
        Task { try? await Task.sleep(for: .milliseconds(120)); lampo = false }
        if fatti.count == bersagli.count { unisci() }
    }

    // MARK: unione
    func unisci() {
        guard !scatti.isEmpty else { return }
        let foto = scatti
        let blocco = dati
        scatti = []
        dati = []
        UIApplication.shared.isIdleTimerDisabled = false
        fase = .unione(0)
        Task.detached(priority: .userInitiated) { [weak self] in
            let L = Cattura.larghezzaPanorama
            let bgra = Panorama.unisci(foto, dati: blocco, larghezza: L) { p in
                Task { @MainActor in self?.fase = .unione(p) }
            }
            let formato = DateFormatter()
            formato.dateFormat = "yyyy-MM-dd_HH-mm-ss"
            let cartella = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            let url = cartella.appendingPathComponent("Panorama360_\(formato.string(from: Date())).jpg")
            let ok = Panorama.immagine(bgra, larghezza: L, altezza: L / 2).map { Panorama.salvaJPEG($0, in: url) } ?? false
            await MainActor.run {
                self?.fase = ok ? .finito(url) : .errore("Non sono riuscito a salvare il panorama.")
            }
        }
    }
}

/// Riceve le immagini dalla fotocamera su una coda in background.
final class Ricevitore: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate, @unchecked Sendable {
    let ultimo: UltimoFotogramma
    init(_ u: UltimoFotogramma) { ultimo = u }
    func captureOutput(_ output: AVCaptureOutput, didOutput sample: CMSampleBuffer, from connection: AVCaptureConnection) {
        if let b = CMSampleBufferGetImageBuffer(sample) { ultimo.metti(b) }
    }
}
