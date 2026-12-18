import Foundation
import AVFoundation
import Vision
import QuartzCore
import simd

/// Receives the webcam frames, asks Vision where the body and face are,
/// and returns the 3D points, the 2D points to draw and the face data.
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

    /// Called (on the video queue) for every analysed frame.
    var onResult: ((BodySample?, [String: CGPoint], CGSize, CVPixelBuffer) -> Void)?

    /// false = body only (side camera): no face or hands, faster
    let full: Bool
    /// true = body and fingers from OUR networks (NostroMotore) instead of Apple Vision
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
    /// fingers from base to tip (the first joint is attached to the wrist)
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
            // if our face network is missing, Apple Vision measures the mouth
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
                // Vision: origin at bottom left -> move it to top left
                points2D[name] = CGPoint(x: ip.x, y: 1 - ip.y)
            }
        }
        if let r = points2D["root"] { sample.rootImageX = Float(r.x) }
        // where the camera is relative to the body: tells us which direction it sees poorly (depth)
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
        // the biggest face is yours
        if let face = faceRequest.results?.max(by: {
            $0.boundingBox.width * $0.boundingBox.height < $1.boundingBox.width * $1.boundingBox.height
        }) {
            if let yaw = face.yaw { sample.faceYaw = yaw.floatValue }
            if let lips = face.landmarks?.outerLips?.pointsInImage(imageSize: size) {
                for (i, q) in lips.enumerated() {
                    points2D["bocca.\(i)"] = CGPoint(x: q.x / size.width, y: 1 - q.y / size.height)
                }
            }
            // opening measured at the CENTRE of the lips (the corners of the mouth
            // stay slightly apart even with the mouth closed), divided by the face height
            if let inner = face.landmarks?.innerLips?.pointsInImage(imageSize: size), inner.count >= 4 {
                let faceH = face.boundingBox.height * size.height
                let xs = inner.map(\.x), ys = inner.map(\.y)
                let cx = xs.reduce(0, +) / CGFloat(xs.count)
                let cy = ys.reduce(0, +) / CGFloat(ys.count)
                let w = (xs.max()! - xs.min()!)
                let mid = inner.filter { abs($0.x - cx) < w * 0.25 }
                let up = mid.filter { $0.y >= cy }.map(\.y)   // Vision: y points up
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

    /// Hands: how closed each finger is (0 = open, 1 = fist) and points to draw.
    private func readHands(into sample: inout BodySample, points: inout [String: CGPoint]) {
        guard let hands = handRequest.results, !hands.isEmpty else { return }
        var used = Set<String>()
        for hand in hands {
            guard let all = try? hand.recognizedPoints(.all),
                  let w = all[.wrist], w.confidence > 0.3 else { continue }
            let wrist = CGPoint(x: w.location.x, y: 1 - w.location.y)
            // which arm it belongs to: the nearest body wrist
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
                // tip close to the wrist relative to the knuckle = finger closed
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
