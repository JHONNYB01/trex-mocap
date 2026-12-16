import Foundation
import simd

// Calcoli sugli angoli del corpo.
// Convenzioni (dal punto di vista di chi si muove davanti alla webcam):
//   headYaw   + = giri la testa verso la TUA sinistra
//   headPitch + = abbassi la testa
//   headRoll  + = inclini la testa verso la tua sinistra
//   torsoPitch + = ti pieghi in avanti
//   torsoSide  + = ti pieghi di lato verso sinistra
//   torsoTwist + = ruoti le spalle verso sinistra
//   bodyYaw    + = giri tutto il corpo verso sinistra
//   sway       + = sposti i fianchi verso la tua sinistra
//   hipFlex    + = gamba in avanti, hipAbd + = gamba aperta di lato
//   knee / elbow = quanto è piegato (0 = dritto)
//   shFlex + = braccio in avanti, shAbd + = braccio aperto di lato
// Tutti in gradi, tranne jaw (0..1) e sway (frazione della larghezza dell'immagine).

struct Frame3 {
    var l: SIMD3<Float>   // sinistra
    var u: SIMD3<Float>   // su
    var f: SIMD3<Float>   // avanti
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

/// Punti del corpo in 3D (metri) e dati del viso, già letti da Vision.
struct BodySample {
    var j: [String: SIMD3<Float>] = [:]
    var rootImageX: Float? = nil
    var faceYaw: Float? = nil        // radianti, come lo dà Vision
    var mouthRatio: Float? = nil     // apertura labbra / larghezza bocca
    var curl: [String: Float] = [:]  // dita: 0 aperta, 1 chiusa
    var camDir: SIMD3<Float>? = nil  // direzione dalla camera verso il corpo (per unire due camere)
    var headAngles: SIMD2<Float>? = nil  // (su/giù, inclinazione) in gradi, dal nostro motore
    var extra: [String: Float] = [:]     // altri angoli in gradi (es. piede rispetto alla gamba)
}

enum Channels {
    static let all = ["jaw", "headYaw", "headPitch", "headRoll",
                      "torsoPitch", "torsoSide", "torsoTwist", "bodyYaw", "sway",
                      "hipFlexL", "hipAbdL", "kneeL", "hipFlexR", "hipAbdR", "kneeR",
                      "shFlexL", "shAbdL", "elbowL", "shFlexR", "shAbdR", "elbowR",
                      "dita1L", "dita2L", "dita1R", "dita2R", "piedeL", "piedeR"]
    /// canali da 0 a 1 (non in gradi) che non passano dalla calibrazione
    static func isUnit(_ k: String) -> Bool { k == "jaw" || k.hasPrefix("dita") }
}

/// Angoli "grezzi": prima di togliere la posa neutra.
func rawAngles(_ s: BodySample) -> [String: Float] {
    var out: [String: Float] = [:]
    let j = s.j
    guard let lh = j["leftHip"], let rh = j["rightHip"], let root = j["root"],
          let cs = j["centerShoulder"], let ls = j["leftShoulder"], let rs = j["rightShoulder"]
    else { return out }

    let worldUp = SIMD3<Float>(0, 1, 0)
    let P = makeFrame(left: lh - rh, up: worldUp)         // bacino
    let T = makeFrame(left: ls - rs, up: cs - root)        // busto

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

/// Bocca: impara da sola come appare chiusa (i valori più bassi degli ultimi 20 s)
/// e quanto la apri di solito; sotto una soglia la considera chiusa del tutto.
final class MouthTracker {
    private var history: [(t: Double, m: Float)] = []
    var closedHint: Float? = nil     // dalla calibrazione (bocca chiusa)
    let deadZone: Float = 0.2        // primo 20% = chiusa
    let minSpan: Float = 0.12        // apertura minima per arrivare a "tutta aperta"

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

/// Toglie la posa neutra (calibrazione).
struct Calibration {
    var neutral: [String: Float] = [:]
    var mouthClosed: Float = 0.03
    var mouthSpan: Float = 0.30     // quanto devi aprire per arrivare a 1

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

/// Filtro "One Euro": toglie il tremolio quando stai fermo, segue bene quando ti muovi.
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
