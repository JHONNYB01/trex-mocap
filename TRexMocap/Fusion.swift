import Foundation
import simd

// Fusione di due viste: webcam frontale + camera laterale (es. iPhone).
//
// Ogni camera dà uno scheletro 3D. Con una sola camera la profondità (lungo la
// direzione in cui guarda la camera) è indovinata e quindi incerta; di lato invece
// la vede bene. L'idea:
//  1. durante la calibrazione si trova la rotazione che sovrappone lo scheletro
//     laterale a quello frontale (metodo di Horn/Kabsch, con quaternioni);
//  2. a ogni fotogramma si combinano le due stime di ogni articolazione pesando
//     ogni direzione con la sua affidabilità: poca fiducia lungo la profondità
//     di una camera, molta di traverso (fusione a "matrici di informazione").

typealias Skeleton = [String: SIMD3<Float>]

enum Fusion {
    /// quanto la profondità è meno precisa del movimento di traverso (rapporto tra varianze)
    static let depthVarianceRatio: Float = 6
    /// oltre questa distanza (metri) le due camere non sono d'accordo: si tiene la frontale
    static let maxDisagreement: Float = 0.25

    /// Baricentro dei punti: più stabile del solo bacino (gli errori si compensano).
    static func centroid(_ s: Skeleton, keys: Set<String>? = nil) -> SIMD3<Float> {
        var c = SIMD3<Float>(0, 0, 0), n: Float = 0
        for (k, p) in s where keys?.contains(k) ?? true { c += p; n += 1 }
        return n > 0 ? c / n : c
    }

    /// Scheletro con il baricentro nell'origine.
    static func centered(_ s: Skeleton, keys: Set<String>? = nil) -> Skeleton {
        let c = centroid(s, keys: keys)
        return s.mapValues { $0 - c }
    }

    /// Rotazione che porta i punti `from` sui punti `to` (già centrati). Metodo di Horn.
    static func bestRotation(from: [SIMD3<Float>], to: [SIMD3<Float>]) -> simd_quatf {
        var S = simd_float3x3(0)   // somma di from * to^T
        for (a, b) in zip(from, to) {
            S += simd_float3x3(columns: (a * b.x, a * b.y, a * b.z))
        }
        let sxx = S[0][0], syx = S[0][1], szx = S[0][2]
        let sxy = S[1][0], syy = S[1][1], szy = S[1][2]
        let sxz = S[2][0], syz = S[2][1], szz = S[2][2]
        let N = simd_float4x4(rows: [
            SIMD4(sxx + syy + szz, syz - szy, szx - sxz, sxy - syx),
            SIMD4(syz - szy, sxx - syy - szz, sxy + syx, szx + sxz),
            SIMD4(szx - sxz, sxy + syx, -sxx + syy - szz, syz + szy),
            SIMD4(sxy - syx, szx + sxz, syz + szy, -sxx - syy + szz),
        ])
        // autovettore dell'autovalore più grande: iterazione delle potenze su N + c·I
        var c: Float = 0
        for i in 0..<4 { c += abs(N[i][0]) + abs(N[i][1]) + abs(N[i][2]) + abs(N[i][3]) }
        let M = N + simd_float4x4(diagonal: SIMD4(repeating: c + 1e-6))
        var v = SIMD4<Float>(1, 0.1, 0.1, 0.1)
        for _ in 0..<200 { v = simd_normalize(M * v) }
        return simd_quatf(ix: v.y, iy: v.z, iz: v.w, r: v.x)
    }

    /// Scambia sinistra e destra (di lato Vision a volte confonde le gambe nascoste).
    static func swapped(_ s: Skeleton) -> Skeleton {
        var o: Skeleton = [:]
        for (k, v) in s {
            if k.hasPrefix("left") { o["right" + k.dropFirst(4)] = v }
            else if k.hasPrefix("right") { o["left" + k.dropFirst(5)] = v }
            else { o[k] = v }
        }
        return o
    }

    static func distance(_ a: Skeleton, _ b: Skeleton) -> Float {
        var d: Float = 0, n: Float = 0
        for (k, p) in a { if let q = b[k] { d += simd_length(p - q); n += 1 } }
        return n > 0 ? d / n : .infinity
    }

    /// Calcola l'allineamento da tante coppie (frontale, laterale) raccolte in calibrazione.
    static func align(pairs: [(Skeleton, Skeleton)]) -> simd_quatf? {
        var from: [SIMD3<Float>] = [], to: [SIMD3<Float>] = []
        for (f, s) in pairs {
            let common = Set(f.keys).intersection(s.keys)
            let fc = centered(f, keys: common), sc = centered(s, keys: common)
            for (k, p) in fc {
                if let q = sc[k] { to.append(p); from.append(q) }
            }
        }
        guard from.count >= 10 else { return nil }
        return bestRotation(from: from, to: to)
    }

    /// Informazione (inverso dell'incertezza) di una camera che guarda lungo `dir`.
    static func information(_ dir: SIMD3<Float>) -> simd_float3x3 {
        let d = simd_normalize(dir)
        let ddT = simd_float3x3(columns: (d * d.x, d * d.y, d * d.z))
        let I = matrix_identity_float3x3
        return (I - ddT) + ddT * (1 / depthVarianceRatio)
    }

    /// Unisce frontale e laterale (già nel sistema della frontale).
    /// frontDir / sideDir: direzione da ogni camera verso il corpo.
    static func fuse(front: Skeleton, side: Skeleton,
                     frontDir: SIMD3<Float>, sideDir: SIMD3<Float>) -> Skeleton {
        let common = Set(front.keys).intersection(side.keys)
        let f = centered(front, keys: common)
        var s = centered(side, keys: common)
        if distance(f, swapped(s)) < distance(f, s) { s = swapped(s) }
        let A = information(frontDir), B = information(sideDir)
        let sumInv = (A + B).inverse
        var out: Skeleton = [:]
        for (k, p) in f {
            guard let q = s[k], simd_length(p - q) < maxDisagreement else { out[k] = p; continue }
            out[k] = sumInv * (A * p + B * q)
        }
        let c = centroid(front, keys: common)
        out = out.mapValues { $0 + c }   // torna alla posizione originale
        return out
    }
}
