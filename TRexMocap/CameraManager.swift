import Foundation
import AVFoundation

/// Gestisce la webcam: elenco delle telecamere, avvio e arresto.
final class CameraManager {
    let session = AVCaptureSession()
    private let output = AVCaptureVideoDataOutput()
    private let videoQueue = DispatchQueue(label: "trexmocap.video", qos: .userInteractive)
    private var currentInput: AVCaptureDeviceInput?

    static func availableCameras() -> [AVCaptureDevice] {
        AVCaptureDevice.DiscoverySession(
            deviceTypes: [.builtInWideAngleCamera, .external, .continuityCamera],
            mediaType: .video, position: .unspecified
        ).devices
    }

    static func requestAccess(_ done: @escaping (Bool) -> Void) {
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized: done(true)
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .video) { ok in DispatchQueue.main.async { done(ok) } }
        default: done(false)
        }
    }

    func configure(delegate: AVCaptureVideoDataOutputSampleBufferDelegate) {
        session.beginConfiguration()
        if session.canSetSessionPreset(.hd1280x720) { session.sessionPreset = .hd1280x720 }
        output.alwaysDiscardsLateVideoFrames = true   // se Vision è lento, salta i fotogrammi vecchi
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.setSampleBufferDelegate(delegate, queue: videoQueue)
        if session.canAddOutput(output) { session.addOutput(output) }
        session.commitConfiguration()
    }

    func use(device: AVCaptureDevice) {
        // Inquadratura automatica (Center Stage) dell'iPhone spenta: lo zoom che cambia da solo
        // cambia la lunghezza delle ossa nell'immagine e la profondità calcolata impazzisce
        AVCaptureDevice.centerStageControlMode = .app
        AVCaptureDevice.isCenterStageEnabled = false
        session.beginConfiguration()
        if let old = currentInput { session.removeInput(old) }
        if let input = try? AVCaptureDeviceInput(device: device), session.canAddInput(input) {
            session.addInput(input)
            currentInput = input
            sceltaFormatoLargo(device)
        }
        session.commitConfiguration()
    }

    /// Sceglie il formato con l'inquadratura più ampia: il 4:3 (per esempio 1920x1440 sull'iPhone)
    /// usa tutto il sensore, mentre il 16:9 a 720p taglia sopra e sotto e sembra già zoomato.
    /// Per riprendere una persona in piedi conta proprio l'altezza dell'inquadratura.
    private func sceltaFormatoLargo(_ device: AVCaptureDevice) {
        func dim(_ f: AVCaptureDevice.Format) -> CMVideoDimensions { CMVideoFormatDescriptionGetDimensions(f.formatDescription) }
        let adatti = device.formats.filter {
            let d = dim($0)
            return d.width >= d.height && d.width <= 1920 && d.height >= 720 &&
                $0.videoSupportedFrameRateRanges.contains { $0.maxFrameRate >= 25 }
        }
        guard let largo = adatti.max(by: {
            let a = dim($0), b = dim($1)
            return (Double(a.height) / Double(a.width), Int(a.width) * Int(a.height)) <
                   (Double(b.height) / Double(b.width), Int(b.width) * Int(b.height))
        }) else { return }
        guard (try? device.lockForConfiguration()) != nil else { return }
        device.activeFormat = largo
        device.unlockForConfiguration()
        let d = dim(largo)
        NSLog("camera %@", "\(device.localizedName): formato \(d.width)x\(d.height)")
    }

    func start() { videoQueue.async { if !self.session.isRunning { self.session.startRunning() } } }
    func stop() { videoQueue.async { if self.session.isRunning { self.session.stopRunning() } } }
}
