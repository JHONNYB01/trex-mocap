import Foundation
import simd

// Body angle calculations.
// Conventions (from the point of view of the person moving in front of the webcam):
//   headYaw   + = you turn your head towards YOUR left
//   headPitch + = you lower your head
//   headRoll  + = you tilt your head towards your left
//   torsoPitch + = you bend forward
//   torsoSide  + = you bend sideways to the left
//   torsoTwist + = you twist your shoulders to the left
//   bodyYaw    + = you turn your whole body to the left
//   sway       + = you shift your hips towards your left
//   hipFlex    + = leg forward, hipAbd + = leg out to the side
//   knee / elbow = how bent it is (0 = straight)
//   shFlex + = arm forward, shAbd + = arm out to the side
// All in degrees, except jaw (0..1) and sway (fraction of the image width).

struct Frame3 {
    var l: SIMD3<Float>   // left
    var u: SIMD3<Float>   // up
    var f: SIMD3<Float>   // forward
}

func makeFrame(left: SIMD3<Float>, up: SIMD3<Float>) -> Frame3 {
    let l = simd_normalize(left)
    let f = simd_normalize(simd_cross(l, up))
    let u = simd_normalize(simd_cross(f, l))
    return Frame3(l: l, u: u, f: f)
}

@inline(__always) func deg(_ r: Float) -> Float { r * 180 / .pi }

func signedAngle(_ a: SIMD3<Float>, _ b: SIMD3<Float>, axis: SIMD3<Float>) -> Float {
    let n = simd_normalize(axis)
    let pa = a - simd_dot(a, n) * n
    let pb = b - simd_dot(b, n) * n
    if simd_length(pa) < 1e-5 || simd_length(pb) < 1e-5 { return 0 }
    return atan2(simd_dot(n, simd_cross(pa, pb)), simd_dot(pa, pb))
}

func angleBetween(_ a: SIMD3<Float>, _ b: SIMD3<Float>) -> Float {
    let la = simd_length(a), lb = simd_length(b)
    if la < 1e-5 || lb < 1e-5 { return 0 }
    return acos(max(-1, min(1, simd_dot(a, b) / (la * lb))))
}

/// Body points in 3D (metres) and face data, already read by Vision.
struct BodySample {
    var j: [String: SIMD3<Float>] = [:]
    var rootImageX: Float? = nil
    var faceYaw: Float? = nil        // radians, as Vision gives it
    var mouthRatio: Float? = nil     // lip opening / mouth width
    var curl: [String: Float] = [:]  // fingers: 0 open, 1 closed
    var camDir: SIMD3<Float>? = nil  // direction from the camera to the body (for fusing two cameras)
    var headAngles: SIMD2<Float>? = nil  // (up/down, tilt) in degrees, from our engine
    var extra: [String: Float] = [:]     // other angles in degrees (e.g. foot relative to the leg)
}

enum Channels {
    static let all = ["jaw", "headYaw", "headPitch", "headRoll",
                      "torsoPitch", "torsoSide", "torsoTwist", "bodyYaw", "sway",
                      "hipFlexL", "hipAbdL", "kneeL", "hipFlexR", "hipAbdR", "kneeR",
                      "shFlexL", "shAbdL", "elbowL", "shFlexR", "shAbdR", "elbowR",
                      "dita1L", "dita2L", "dita1R", "dita2R", "piedeL", "piedeR"]
    /// channels from 0 to 1 (not in degrees) that skip calibration
    static func isUnit(_ k: String) -> Bool { k == "jaw" || k.hasPrefix("dita") }
}

/// "Raw" angles: before subtracting the neutral pose.
func rawAngles(_ s: BodySample) -> [String: Float] {
    var out: [String: Float] = [:]
    let j = s.j
    guard let lh = j["leftHip"], let rh = j["rightHip"], let root = j["root"],
          let cs = j["centerShoulder"], let ls = j["leftShoulder"], let rs = j["rightShoulder"]
    else { return out }

    let worldUp = SIMD3<Float>(0, 1, 0)
    let P = makeFrame(left: lh - rh, up: worldUp)         // pelvis
    let T = makeFrame(left: ls - rs, up: cs - root)        // torso

    let torso = cs - root
    out["torsoPitch"] = deg(atan2(simd_dot(torso, P.f), simd_dot(torso, P.u)))
    out["torsoSide"] = deg(atan2(simd_dot(torso, P.l), simd_dot(torso, P.u)))
    out["torsoTwist"] = deg(signedAngle(P.l, ls - rs, axis: P.u))
    out["bodyYaw"] = deg(signedAngle(SIMD3<Float>(1, 0, 0), P.l, axis: worldUp))

    if let ha = s.headAngles {
        out["headPitch"] = ha.x
        out["headRoll"] = ha.y
    } else if let th = j["topHead"] {
        let h = th - cs
        out["headPitch"] = deg(atan2(simd_dot(h, T.f), simd_dot(h, T.u)))
        out["headRoll"] = deg(atan2(simd_dot(h, T.l), simd_dot(h, T.u)))
    }
    if let y = s.faceYaw { out["headYaw"] = deg(y) }
    if let x = s.rootImageX { out["sway"] = x }

    for (side, sign) in [("L", Float(1)), ("R", Float(-1))] {
        let pre = side == "L" ? "left" : "right"
        if let hip = j[pre + "Hip"], let knee = j[pre + "Knee"], let ankle = j[pre + "Ankle"] {
            let t = knee - hip
            out["hipFlex" + side] = deg(atan2(simd_dot(t, P.f), -simd_dot(t, P.u)))
            out["hipAbd" + side] = deg(atan2(sign * simd_dot(t, P.l), -simd_dot(t, P.u)))
            out["knee" + side] = deg(angleBetween(t, ankle - knee))
        }
        if let sh = j[pre + "Shoulder"], let el = j[pre + "Elbow"], let wr = j[pre + "Wrist"] {
            let a = el - sh
            out["shFlex" + side] = deg(atan2(simd_dot(a, T.f), -simd_dot(a, T.u)))
            out["shAbd" + side] = deg(atan2(sign * simd_dot(a, T.l), -simd_dot(a, T.u)))
            out["elbow" + side] = deg(angleBetween(a, wr - el))
        }
    }
    if let m = s.mouthRatio { out["mouth"] = m }
    for (k, v) in s.extra { out[k] = v }
    for (k, v) in s.curl { out[k] = v }
    return out
}

func wrapDeg(_ a: Float) -> Float {
    var x = a.truncatingRemainder(dividingBy: 360)
    if x > 180 { x -= 360 }
    if x < -180 { x += 360 }
    return x
}

/// Mouth: learns by itself what it looks like closed (the lowest values of the last 20 s)
/// and how wide you usually open it; below a threshold it counts as fully closed.
final class MouthTracker {
    private var history: [(t: Double, m: Float)] = []
    var closedHint: Float? = nil     // from calibration (mouth closed)
    let deadZone: Float = 0.2        // first 20% = closed
    let minSpan: Float = 0.12        // minimum opening needed to reach "fully open"

    func reset() { history.removeAll() }

    func jaw(_ m: Float, t: Double) -> Float {
        history.append((t, m))
        history.removeAll { t - $0.t > 20 }
        let sorted = history.map(\.m).sorted()
        func pct(_ p: Float) -> Float { sorted[min(sorted.count - 1, Int(Float(sorted.count - 1) * p))] }
        var closed = pct(0.10)
        if let h = closedHint { closed = sorted.count < 30 ? h : min(closed, h + 0.02) }
        let span = max(minSpan, pct(0.97) - closed)
        let raw = (m - closed) / span
        return max(0, min(1, (raw - deadZone) / (1 - deadZone)))
    }
}

/// Subtracts the neutral pose (calibration).
struct Calibration {
    var neutral: [String: Float] = [:]
    var mouthClosed: Float = 0.03
    var mouthSpan: Float = 0.30     // how wide you must open to reach 1

    func apply(_ raw: [String: Float]) -> [String: Float] {
        var out: [String: Float] = [:]
        for (k, v) in raw where k.hasPrefix("dita") { out[k] = v }
        for (k, v) in raw where k != "mouth" && !k.hasPrefix("dita") {
            let n = neutral[k] ?? 0
            out[k] = (k == "sway") ? (v - n) : wrapDeg(v - n)
        }
        return out
    }
}

/// "One Euro" filter: removes jitter when you stand still, follows well when you move.
final class OneEuro {
    var minCutoff: Float, beta: Float, dCutoff: Float = 1
    private var x: Float?, dx: Float = 0, lastT: Double?
    init(minCutoff: Float = 1.2, beta: Float = 0.02) { self.minCutoff = minCutoff; self.beta = beta }

    private func alpha(_ cutoff: Float, _ dt: Float) -> Float {
        let tau = 1 / (2 * .pi * cutoff)
        return 1 / (1 + tau / dt)
    }

    func filter(_ v: Float, t: Double) -> Float {
        guard let px = x, let pt = lastT else { x = v; lastT = t; return v }
        let dt = Float(max(1e-3, t - pt))
        let d = (v - px) / dt
        dx += alpha(dCutoff, dt) * (d - dx)
        let cutoff = minCutoff + beta * abs(dx)
        let nx = px + alpha(cutoff, dt) * (v - px)
        x = nx; lastT = t
        return nx
    }
}
