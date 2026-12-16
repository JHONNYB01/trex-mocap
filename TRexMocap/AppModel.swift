import Foundation
import AVFoundation
import SwiftUI
import CoreImage
import AppKit
import simd

/// Tiene insieme webcam, Vision, calibrazione, filtri e invio a Blender.
final class AppModel: ObservableObject {
    // stato mostrato a schermo
    @Published var cameras: [AVCaptureDevice] = []
    @Published var selectedCameraID: String = "" { didSet { switchCamera() } }
    @Published var cameraAllowed: Bool? = nil
    @Published var tracking = false
    @Published var fps: Double = 0
    @Published var points2D: [String: CGPoint] = [:]
    @Published var frame: CGImage? = nil
    @Published var videoAspect: CGFloat = 16.0 / 9.0
    @Published var values: [String: Float] = [:]
    @Published var calibrated = false
    @Published var countdown: Int? = nil
    @Published var sending = true { didSet { updateSender() } }
    @Published var portText = "9100" { didSet { updateSender() } }
    @Published var recording = false
    @Published var showLabels = true
    /// true = corpo e dita trovati dalle NOSTRE reti (addestrate da noi), false = Apple Vision
    @Published var usaNostra = false {
        didSet {
            engine.usaNostro = usaNostra
            lock.lock(); filters.removeAll(); lastValues = [:]; lock.unlock()
            calibrated = false
        }
    }
    var nostraDisponibile: Bool { engine.nostro.pronto }
    // seconda camera (laterale, es. iPhone)
    @Published var sideCameraID: String = "" { didSet { switchSide() } }
    @Published var sideFrame: CGImage? = nil
    @Published var sidePoints: [String: CGPoint] = [:]
    @Published var sideAspect: CGFloat = 16.0 / 9.0
    @Published var sideTracking = false
    @Published var sideFps: Double = 0
    @Published var sideAligned = false
    @Published var fusionActive = false
    // regista AI
    @Published var directorText = "Il T-rex annusa l'aria, si accorge di qualcosa e ruggisce"
    @Published var directorBusy = false
    @Published var directorResult: String? = nil
    @Published var directorError: String? = nil
    @Published var playing = false
    private var lastMove: [RecordedFrame] = []
    @Published var recordSeconds: Double = 0
    @Published var lastSavedJSON: URL? = nil
    @Published var saveError: String? = nil

    let camera = CameraManager()
    private let engine = PoseEngine()
    let sideCamera = CameraManager()
    private let sideEngine = PoseEngine(full: false)
    private let sender = UDPSender()
    private let ciContext = CIContext()

    // stato usato dalla coda video (protetto dal lucchetto)
    private let lock = NSLock()
    private var calibration = Calibration()
    private let mouth = MouthTracker()
    private var filters: [String: OneEuro] = [:]
    private var calibrationFrames: [(front: BodySample, side: (j: Skeleton, dir: SIMD3<Float>)?)]? = nil
    private var latestSide: (j: Skeleton, dir: SIMD3<Float>, t: Double)? = nil
    private var sideAlign: simd_quatf? = nil
    private var sideFrameTimes: [Double] = []
    private var lastSideUI: Double = 0
    private var lastValues: [String: Float] = [:]
    private var frameTimes: [Double] = []
    private var lastUIUpdate: Double = 0
    private var recFrames: [RecordedFrame]? = nil   // nil = non sto registrando
    private var recStart: Double = 0
    private var isPlaying = false

    init() {
        engine.onResult = { [weak self] sample, pts, size, pixels in
            self?.handle(sample: sample, points: pts, size: size, pixels: pixels)
        }
        camera.configure(delegate: engine)
        sideEngine.onResult = { [weak self] sample, pts, size, pixels in
            self?.handleSide(sample: sample, points: pts, size: size, pixels: pixels)
        }
        sideCamera.configure(delegate: sideEngine)
        updateSender()
    }

    func startUp() {
        CameraManager.requestAccess { [weak self] ok in
            guard let self else { return }
            self.cameraAllowed = ok
            guard ok else { return }
            self.cameras = CameraManager.availableCameras()
            let builtIn = self.cameras.first { $0.deviceType == .builtInWideAngleCamera } ?? self.cameras.first
            if let d = builtIn { self.selectedCameraID = d.uniqueID }
            self.camera.start()
        }
    }

    private func switchCamera() {
        guard let d = cameras.first(where: { $0.uniqueID == selectedCameraID }) else { return }
        camera.use(device: d)
        if sideCameraID == selectedCameraID { sideCameraID = "" }
    }

    func refreshCameras() {
        cameras = CameraManager.availableCameras()
    }

    private func switchSide() {
        lock.lock(); latestSide = nil; sideAlign = nil; lock.unlock()
        sideAligned = false
        fusionActive = false
        guard !sideCameraID.isEmpty, let d = cameras.first(where: { $0.uniqueID == sideCameraID }) else {
            sideCamera.stop()
            sideFrame = nil
            sidePoints = [:]
            sideTracking = false
            return
        }
        sideCamera.use(device: d)
        sideCamera.start()
    }

    /// Camera laterale: tiene solo l'ultimo scheletro, che la frontale userà per la fusione.
    private func handleSide(sample: BodySample?, points: [String: CGPoint], size: CGSize, pixels: CVPixelBuffer) {
        let now = CACurrentMediaTime()
        lock.lock()
        sideFrameTimes.append(now)
        sideFrameTimes.removeAll { now - $0 > 1 }
        let ok = (sample?.j.count ?? 0) >= 12 && sample?.camDir != nil
        if ok, let s = sample, let d = s.camDir { latestSide = (s.j, d, now) }
        let fpsNow = Double(sideFrameTimes.count)
        let updateUI = now - lastSideUI > 1.0 / 12.0
        if updateUI { lastSideUI = now }
        lock.unlock()
        guard updateUI else { return }
        let ci = CIImage(cvPixelBuffer: pixels)
        let image = ciContext.createCGImage(ci, from: ci.extent)
        DispatchQueue.main.async {
            guard !self.sideCameraID.isEmpty else { return }
            self.sideFrame = image
            self.sidePoints = points
            self.sideTracking = ok
            self.sideFps = fpsNow
            if size.height > 0 { self.sideAspect = size.width / size.height }
        }
    }

    private func updateSender() {
        if sending, let p = UInt16(portText) { sender.open(port: p) } else { sender.close() }
    }

    /// Conto alla rovescia di 3 secondi, poi registra la posa neutra per mezzo secondo.
    func startCalibration() {
        countdown = 3
        tick()
    }

    private func tick() {
        guard let c = countdown else { return }
        if c == 0 {
            lock.lock(); calibrationFrames = []; lock.unlock()
            countdown = nil
            return
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
            guard let self else { return }
            self.countdown = c - 1
            self.tick()
        }
    }

    // MARK: coda video

    private func handle(sample original: BodySample?, points: [String: CGPoint], size: CGSize, pixels: CVPixelBuffer) {
        let now = CACurrentMediaTime()
        var sample = original
        var fusedNow = false
        var out: [String: Float] = [:]
        var ok = false
        var justCalibrated = false

        lock.lock()
        let isPlaying = self.isPlaying
        frameTimes.append(now)
        frameTimes.removeAll { now - $0 > 1 }

        // seconda camera: se c'è uno scheletro laterale recente e le camere sono allineate, unisci
        var sideSnap: (j: Skeleton, dir: SIMD3<Float>)? = nil
        if let ls = latestSide, now - ls.t < 0.25 { sideSnap = (ls.j, ls.dir) }
        if var s = sample, let snap = sideSnap, let q = sideAlign, let fd = s.camDir {
            s.j = Fusion.fuse(front: s.j, side: snap.j.mapValues { q.act($0) },
                              frontDir: fd, sideDir: q.act(snap.dir))
            sample = s
            fusedNow = true
        }
        let alignedNow = sideAlign != nil

        if let s = sample {
            let raw = rawAngles(s)
            ok = raw["torsoPitch"] != nil
            if ok, calibrationFrames != nil, let o = original {
                calibrationFrames!.append((o, sideSnap))
                if calibrationFrames!.count >= 15 {
                    // allinea la camera laterale alla frontale con la posa neutra
                    let pairs = calibrationFrames!.compactMap { f in f.side.map { (f.front.j, $0.j) } }
                    sideAlign = pairs.count >= 8 ? Fusion.align(pairs: pairs) : nil
                    // posa neutra calcolata come verrà calcolata dopo (unita, se ci sono due camere)
                    let raws = calibrationFrames!.map { f -> [String: Float] in
                        var s2 = f.front
                        if let q = sideAlign, let side = f.side, let fd = s2.camDir {
                            s2.j = Fusion.fuse(front: s2.j, side: side.j.mapValues { q.act($0) },
                                               frontDir: fd, sideDir: q.act(side.dir))
                        }
                        return rawAngles(s2)
                    }
                    calibration.neutral = average(raws)
                    mouth.closedHint = calibration.neutral["mouth"]
                    mouth.reset()
                    calibrationFrames = nil
                    filters.removeAll()
                    justCalibrated = true
                }
            }
            if ok {
                var cal = calibration.apply(raw)
                if let m = raw["mouth"] { cal["jaw"] = mouth.jaw(m, t: now) }
                for (k, v) in cal {
                    let unit = Channels.isUnit(k)
                    let f = filters[k] ?? OneEuro(minCutoff: unit ? 2.0 : 1.2, beta: unit ? 2.0 : 0.02)
                    filters[k] = f
                    out[k] = f.filter(v, t: now)
                }
                // se per un attimo non vede bocca o mani, tiene l'ultimo valore
                for (k, v) in lastValues where out[k] == nil { out[k] = v }
                lastValues = out
            } else {
                out = lastValues
            }
        } else {
            out = lastValues
        }
        var recElapsed: Double? = nil
        if recFrames != nil {
            recElapsed = now - recStart
            recFrames!.append(RecordedFrame(t: now - recStart, ok: ok, v: out))
        }
        let fpsNow = Double(frameTimes.count)
        let updateUI = now - lastUIUpdate > 1.0 / 20.0
        if updateUI { lastUIUpdate = now }
        lock.unlock()

        if !isPlaying { sender.send(values: out, tracking: ok) }

        if updateUI || justCalibrated {
            // l'immagine mostrata è la stessa analizzata da Vision: video e scheletro coincidono
            let ci = CIImage(cvPixelBuffer: pixels)
            let image = ciContext.createCGImage(ci, from: ci.extent)
            DispatchQueue.main.async {
                self.frame = image
                self.tracking = ok
                self.fps = fpsNow
                self.points2D = points
                if size.height > 0 { self.videoAspect = size.width / size.height }
                self.values = out
                if justCalibrated { self.calibrated = true }
                if let e = recElapsed { self.recordSeconds = e }
                self.fusionActive = fusedNow
                self.sideAligned = alignedNow
            }
        }
    }

    // MARK: registrazione su file

    func toggleRecording() {
        if recording { stopRecording() } else { startRecording() }
    }

    private func startRecording() {
        lock.lock(); recFrames = []; recStart = CACurrentMediaTime(); lock.unlock()
        recording = true
        recordSeconds = 0
        saveError = nil
    }

    private func stopRecording() {
        lock.lock(); let frames = recFrames ?? []; recFrames = nil; lock.unlock()
        recording = false
        do {
            lastSavedJSON = try RecordingWriter.save(frames: frames, calibrated: calibrated)
        } catch {
            saveError = "Non sono riuscito a salvare: \(error.localizedDescription)"
        }
    }

    // MARK: regista AI

    var directorAvailable: Bool { Director.available }
    var directorUnavailableReason: String { Director.unavailableReason }

    @MainActor
    func createMove() async {
        let text = directorText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !directorBusy else { return }
        directorBusy = true
        directorError = nil
        defer { directorBusy = false }
        do {
            let m = try await Director.create(text)
            let frames = Director.frames(from: m)
            lastMove = frames
            let slug = m.nome.lowercased().filter { $0.isLetter || $0.isNumber || $0 == "_" }
            lastSavedJSON = try RecordingWriter.save(
                frames: frames, calibrated: true, prefix: "ai_" + (slug.isEmpty ? "mossa" : String(slug.prefix(30))),
                extra: ["richiesta": text, "spiegazione": m.spiegazione, "generato_da": "Apple Intelligence (sul Mac)"])
            directorResult = "\(m.nome) – \(String(format: "%.1f", m.durata)) s, \(m.pose.count) pose chiave.\n\(m.spiegazione)"
            play(frames)
        } catch {
            directorError = "Il modello non è riuscito a creare la mossa: \(error.localizedDescription)"
        }
    }

    func replayMove() { play(lastMove) }

    /// Manda la mossa a Blender in tempo reale, come se fosse il mocap.
    private func play(_ frames: [RecordedFrame]) {
        guard !frames.isEmpty else { return }
        lock.lock(); isPlaying = true; lock.unlock()
        playing = true
        let q = DispatchQueue(label: "regista")
        let start = DispatchTime.now()
        for f in frames {
            q.asyncAfter(deadline: start + f.t) { [weak self] in self?.sender.send(values: f.v, tracking: true) }
        }
        q.asyncAfter(deadline: start + (frames.last!.t + 0.6)) { [weak self] in
            guard let self else { return }
            self.lock.lock(); self.isPlaying = false; self.lock.unlock()
            DispatchQueue.main.async { self.playing = false }
        }
    }

    func showInFinder() {
        if let u = lastSavedJSON { NSWorkspace.shared.activateFileViewerSelecting([u]) }
    }

    private func average(_ list: [[String: Float]]) -> [String: Float] {
        var sum: [String: Float] = [:], count: [String: Float] = [:]
        for d in list { for (k, v) in d { sum[k, default: 0] += v; count[k, default: 0] += 1 } }
        var out: [String: Float] = [:]
        for (k, s) in sum { out[k] = s / count[k]! }
        return out
    }
}
