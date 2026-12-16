import Foundation
import AVFoundation
import Vision
import QuartzCore
import simd

/// Riceve i fotogrammi della webcam, chiede a Vision dove sono corpo e viso,
/// e restituisce i punti 3D, i punti 2D da disegnare e i dati del viso.
final class PoseEngine: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    typealias J = VNHumanBodyPose3DObservation.JointName

    static let joints: [(String, J)] = [
        ("root", .root), ("spine", .spine), ("centerShoulder", .centerShoulder),
        ("centerHead", .centerHead), ("topHead", .topHead),
        ("leftShoulder", .leftShoulder), ("leftElbow", .leftElbow), ("leftWrist", .leftWrist),
        ("rightShoulder", .rightShoulder), ("rightElbow", .rightElbow), ("rightWrist", .rightWrist),
        ("leftHip", .leftHip), ("leftKnee", .leftKnee), ("leftAnkle", .leftAnkle),
        ("rightHip", .rightHip), ("rightKnee", .rightKnee), ("rightAnkle", .rightAnkle),
    ]

    /// Chiamata (sulla coda video) a ogni fotogramma analizzato.
    var onResult: ((BodySample?, [String: CGPoint], CGSize, CVPixelBuffer) -> Void)?

    /// false = solo il corpo (camera laterale): niente viso e mani, più veloce
    let full: Bool
    /// true = corpo e dita dalle NOSTRE reti (NostroMotore) invece che da Apple Vision
    var usaNostro = false
    let nostro = NostroMotore()
    init(full: Bool = true) { self.full = full; super.init() }

    private let bodyRequest = VNDetectHumanBodyPose3DRequest()
    private let faceRequest = VNDetectFaceLandmarksRequest()
    private let handRequest: VNDetectHumanHandPoseRequest = {
        let r = VNDetectHumanHandPoseRequest()
        r.maximumHandCount = 2
        return r
    }()

    typealias HJ = VNHumanHandPoseObservation.JointName
    /// dita dalla base alla punta (la prima è attaccata al polso)
    static let fingers: [(String, [HJ])] = [
        ("pollice", [.thumbCMC, .thumbMP, .thumbIP, .thumbTip]),
        ("indice", [.indexMCP, .indexPIP, .indexDIP, .indexTip]),
        ("medio", [.middleMCP, .middlePIP, .middleDIP, .middleTip]),
        ("anulare", [.ringMCP, .ringPIP, .ringDIP, .ringTip]),
        ("mignolo", [.littleMCP, .littlePIP, .littleDIP, .littleTip]),
    ]

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let size = CGSize(width: CVPixelBufferGetWidth(pixels), height: CVPixelBufferGetHeight(pixels))
        let handler = VNImageRequestHandler(cvPixelBuffer: pixels, orientation: .up, options: [:])
        if usaNostro && full && nostro.pronto {
            var (sample, points) = nostro.analizza(pixels, tempo: CACurrentMediaTime())
            // se manca la nostra rete del viso, la bocca la misura Apple Vision
            if sample != nil, !nostro.haViso, (try? handler.perform([faceRequest])) != nil {
                leggiBocca(into: &sample!, points: &points, size: size)
            }
            onResult?(sample, points, size, pixels)
            return
        }
        do {
            try handler.perform(full ? [bodyRequest, faceRequest, handRequest] : [bodyRequest])
        } catch {
            onResult?(nil, [:], size, pixels)
            return
        }

        guard let body = bodyRequest.results?.first else {
            onResult?(nil, [:], size, pixels)
            return
        }

        var sample = BodySample()
        var points2D: [String: CGPoint] = [:]
        for (name, joint) in Self.joints {
            if let p = try? body.recognizedPoint(joint) {
                let c = p.position.columns.3
                sample.j[name] = SIMD3<Float>(c.x, c.y, c.z)
            }
            if let ip = try? body.pointInImage(joint) {
                // Vision: origine in basso a sinistra -> la portiamo in alto a sinistra
                points2D[name] = CGPoint(x: ip.x, y: 1 - ip.y)
            }
        }
        if let r = points2D["root"] { sample.rootImageX = Float(r.x) }
        // dove sta la camera rispetto al corpo: serve per sapere quale direzione vede male (la profondità)
        let cam = body.cameraOriginMatrix.columns.3
        let toBody = -SIMD3<Float>(cam.x, cam.y, cam.z)
        if simd_length(toBody) > 0.1 { sample.camDir = simd_normalize(toBody) }
        guard full else {
            onResult?(sample, points2D, size, pixels)
            return
        }

        leggiBocca(into: &sample, points: &points2D, size: size)
        readHands(into: &sample, points: &points2D)
        onResult?(sample, points2D, size, pixels)
    }

    private func leggiBocca(into sample: inout BodySample, points points2D: inout [String: CGPoint], size: CGSize) {
        // il viso più grande è il tuo
        if let face = faceRequest.results?.max(by: {
            $0.boundingBox.width * $0.boundingBox.height < $1.boundingBox.width * $1.boundingBox.height
        }) {
            if let yaw = face.yaw { sample.faceYaw = yaw.floatValue }
            if let lips = face.landmarks?.outerLips?.pointsInImage(imageSize: size) {
                for (i, q) in lips.enumerated() {
                    points2D["bocca.\(i)"] = CGPoint(x: q.x / size.width, y: 1 - q.y / size.height)
                }
            }
            // apertura misurata al CENTRO delle labbra (gli angoli della bocca
            // restano un po' separati anche a bocca chiusa), divisa per l'altezza del viso
            if let inner = face.landmarks?.innerLips?.pointsInImage(imageSize: size), inner.count >= 4 {
                let faceH = face.boundingBox.height * size.height
                let xs = inner.map(\.x), ys = inner.map(\.y)
                let cx = xs.reduce(0, +) / CGFloat(xs.count)
                let cy = ys.reduce(0, +) / CGFloat(ys.count)
                let w = (xs.max()! - xs.min()!)
                let mid = inner.filter { abs($0.x - cx) < w * 0.25 }
                let up = mid.filter { $0.y >= cy }.map(\.y)   // Vision: y verso l'alto
                let down = mid.filter { $0.y < cy }.map(\.y)
                if faceH > 1, !up.isEmpty, !down.isEmpty {
                    let gap = up.reduce(0, +) / CGFloat(up.count) - down.reduce(0, +) / CGFloat(down.count)
                    sample.mouthRatio = Float(max(0, gap) / faceH)
                } else if faceH > 1 {
                    sample.mouthRatio = 0
                }
            }
        }
    }

    /// Mani: quanto è chiusa ogni dita (0 = aperta, 1 = pugno) e punti da disegnare.
    private func readHands(into sample: inout BodySample, points: inout [String: CGPoint]) {
        guard let hands = handRequest.results, !hands.isEmpty else { return }
        var used = Set<String>()
        for hand in hands {
            guard let all = try? hand.recognizedPoints(.all),
                  let w = all[.wrist], w.confidence > 0.3 else { continue }
            let wrist = CGPoint(x: w.location.x, y: 1 - w.location.y)
            // a quale braccio appartiene: il polso del corpo più vicino
            var side = ""
            var best = CGFloat.greatestFiniteMagnitude
            for (s, name) in [("L", "leftWrist"), ("R", "rightWrist")] where !used.contains(s) {
                if let bw = points[name] {
                    let d = hypot(bw.x - wrist.x, bw.y - wrist.y)
                    if d < best && d < 0.15 { best = d; side = s }
                }
            }
            if side.isEmpty { continue }
            used.insert(side)
            points["mano.\(side).polso"] = wrist

            var curl: [String: Float] = [:]
            for (fname, joints) in Self.fingers {
                let pts = joints.map { j -> CGPoint? in
                    guard let p = all[j], p.confidence > 0.3 else { return nil }
                    return CGPoint(x: p.location.x, y: 1 - p.location.y)
                }
                for (i, p) in pts.enumerated() { if let p { points["mano.\(side).\(fname).\(i)"] = p } }
                // punta vicina al polso rispetto alla nocca = dito chiuso
                if fname != "pollice", let base = pts[0], let tip = pts[3] {
                    let palm = hypot(base.x - wrist.x, base.y - wrist.y)
                    if palm > 0.005 {
                        let r = Float(hypot(tip.x - wrist.x, tip.y - wrist.y) / palm)
                        curl[fname] = max(0, min(1, (1.85 - r) / 0.8))
                    }
                }
            }
            if let i = curl["indice"] { sample.curl["dita1" + side] = i }
            let rest = ["medio", "anulare", "mignolo"].compactMap { curl[$0] }
            if !rest.isEmpty { sample.curl["dita2" + side] = rest.reduce(0, +) / Float(rest.count) }
        }
    }
}
