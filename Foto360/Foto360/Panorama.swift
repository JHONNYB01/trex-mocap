import Foundation
import simd
import CoreGraphics
import ImageIO

/// Una foto scattata durante il giro, con l'orientamento del telefono in quel momento.
struct Scatto {
    var inizio: Int               // dove comincia la foto nel blocco unico di pixel (BGRA)
    var larghezza: Int
    var altezza: Int
    var orientamento: simd_quatf  // porta le direzioni del telefono nel mondo (Z in alto)
    var fuoco: Float              // lunghezza focale in pixel
}

/// Geometria comune a guida e unione.
/// Telefono in verticale: x a destra, y verso l'alto, la fotocamera guarda verso -z.
enum Geometria {
    /// Direzione nel mondo di un punto (u, v) dell'immagine panoramica.
    /// Stessa convenzione di Blender (Environment Texture, equirettangolare):
    /// u = 0.5 guarda verso +X, v = 1 è lo zenit.
    static func direzione(u: Float, v: Float) -> SIMD3<Float> {
        let lon = (0.5 - u) * 2 * .pi
        let lat = (v - 0.5) * .pi
        return SIMD3(cos(lat) * cos(lon), cos(lat) * sin(lon), sin(lat))
    }

    /// Direzione dal centro di un anello (latitudine, longitudine in gradi).
    static func direzione(lat: Float, lon: Float) -> SIMD3<Float> {
        let a = lat * .pi / 180, b = lon * .pi / 180
        return SIMD3(cos(a) * cos(b), cos(a) * sin(b), sin(a))
    }

    /// Dove cade una direzione del mondo nell'immagine della fotocamera (pixel),
    /// oppure nil se sta dietro.
    static func proietta(_ d: SIMD3<Float>, orientamento q: simd_quatf,
                         fuoco f: Float, larghezza w: Int, altezza h: Int) -> SIMD2<Float>? {
        let p = q.inverse.act(d)
        guard p.z < -1e-4 else { return nil }
        return SIMD2(Float(w) / 2 + f * p.x / -p.z,
                     Float(h) / 2 - f * p.y / -p.z)
    }

    /// Bersagli da fotografare: anelli a diverse altezze, abbastanza fitti da sovrapporsi.
    static func bersagli(campoOrizzontale: Float, campoVerticale: Float) -> [SIMD3<Float>] {
        var out: [SIMD3<Float>] = []
        let passoV = campoVerticale * 0.65
        var anelli: [Float] = [0]
        var lat = passoV
        while lat < 80 {
            anelli += [lat, -lat]
            lat += passoV
        }
        anelli += [84, -84]
        for a in anelli {
            let giro = 360 * cos(a * .pi / 180)
            let n = max(3, Int(ceil(giro / (campoOrizzontale * 0.6))))
            let sfasa: Float = Int(abs(a) / max(passoV, 1)) % 2 == 0 ? 0 : 180 / Float(n)
            for i in 0..<n {
                out.append(direzione(lat: a, lon: sfasa + Float(i) * 360 / Float(n)))
            }
        }
        return out
    }
}

enum Panorama {
    /// Unisce gli scatti in un'immagine equirettangolare BGRA larga `larghezza` (alta metà).
    /// `dati` contiene tutte le foto una dopo l'altra (così non si duplicano in memoria).
    static func unisci(_ scatti: [Scatto], dati tutti: [UInt8], larghezza W: Int,
                       progresso: ((Double) -> Void)? = nil) -> [UInt8] {
        let H = W / 2
        struct Prep {
            let inv: simd_float3x3
            let avanti: SIMD3<Float>
            let soglia: Float
            let cx, cy, f: Float
            let w, h, inizio: Int
        }
        var preps: [Prep] = []
        for s in scatti {
            let m = simd_float3x3(s.orientamento)
            let mezzaDiag = atan(hypot(Float(s.larghezza), Float(s.altezza)) / 2 / s.fuoco)
            preps.append(Prep(inv: m.transpose, avanti: m * SIMD3(0, 0, -1),
                              soglia: cos(min(mezzaDiag + 0.02, 1.5)),
                              cx: Float(s.larghezza) / 2, cy: Float(s.altezza) / 2, f: s.fuoco,
                              w: s.larghezza, h: s.altezza, inizio: s.inizio))
        }
        var out = [UInt8](repeating: 0, count: W * H * 4)
        var pieno = [Bool](repeating: false, count: W * H)
        let righeFatte = UnsafeMutablePointer<Int>.allocate(capacity: 1)
        righeFatte.pointee = 0
        let blocco = NSLock()

        tutti.withUnsafeBufferPointer { src in
            out.withUnsafeMutableBufferPointer { o in
                pieno.withUnsafeMutableBufferPointer { pn in
                    DispatchQueue.concurrentPerform(iterations: H) { r in
                        let v = 1 - (Float(r) + 0.5) / Float(H)
                        for c in 0..<W {
                            let u = (Float(c) + 0.5) / Float(W)
                            let d = Geometria.direzione(u: u, v: v)
                            var acc = SIMD3<Float>(0, 0, 0)
                            var somma: Float = 0
                            for p in preps where simd_dot(p.avanti, d) > p.soglia {
                                let q = p.inv * d
                                if q.z >= -1e-4 { continue }
                                let x = p.cx + p.f * q.x / -q.z
                                let y = p.cy - p.f * q.y / -q.z
                                let wf = Float(p.w - 1), hf = Float(p.h - 1)
                                if x < 0 || y < 0 || x > wf || y > hf { continue }
                                // più peso al centro della foto: i bordi si sfumano
                                let ex = min(x, wf - x) / (wf / 2)
                                let ey = min(y, hf - y) / (hf / 2)
                                var peso = ex * ey
                                // quasi solo la foto più centrata: meno "fantasmi" dove le foto non combaciano
                                peso = peso * peso * peso * peso * peso * peso
                                if peso < 1e-6 { continue }
                                // campionamento bilineare
                                let x0 = Int(x), y0 = Int(y)
                                let x1 = min(x0 + 1, p.w - 1), y1 = min(y0 + 1, p.h - 1)
                                let fx = x - Float(x0), fy = y - Float(y0)
                                @inline(__always) func px(_ xx: Int, _ yy: Int) -> SIMD3<Float> {
                                    let i = p.inizio + (yy * p.w + xx) * 4
                                    return SIMD3(Float(src[i + 2]), Float(src[i + 1]), Float(src[i]))
                                }
                                let col = (px(x0, y0) * (1 - fx) + px(x1, y0) * fx) * (1 - fy)
                                        + (px(x0, y1) * (1 - fx) + px(x1, y1) * fx) * fy
                                acc += col * peso
                                somma += peso
                            }
                            let i = (r * W + c) * 4
                            if somma > 0 {
                                let col = acc / somma
                                o[i] = UInt8(clamping: Int(col.z.rounded()))
                                o[i + 1] = UInt8(clamping: Int(col.y.rounded()))
                                o[i + 2] = UInt8(clamping: Int(col.x.rounded()))
                                o[i + 3] = 255
                                pn[r * W + c] = true
                            }
                        }
                        if let progresso {
                            blocco.lock()
                            righeFatte.pointee += 1
                            let n = righeFatte.pointee
                            blocco.unlock()
                            if n % 32 == 0 { progresso(Double(n) / Double(H)) }
                        }
                    }
                }
            }
        }
        righeFatte.deallocate()
        riempiBuchi(&out, pieno: pieno, W: W, H: H)
        return out
    }

    /// Dove non c'è nessuna foto (fessure tra gli scatti, sotto i piedi) sfuma i colori
    /// delle parti vicine: una griglia più piccola viene riempita dai bordi verso
    /// l'interno e poi riportata a piena grandezza.
    private static func riempiBuchi(_ img: inout [UInt8], pieno: [Bool], W: Int, H: Int) {
        guard pieno.contains(false) else { return }
        let k = 8
        let gw = W / k, gh = H / k
        var col = [SIMD3<Float>](repeating: .zero, count: gw * gh)
        var n = [Float](repeating: 0, count: gw * gh)
        for r in 0..<H {
            for c in 0..<W where pieno[r * W + c] {
                let i = (r * W + c) * 4, g = (r / k) * gw + c / k
                col[g] += SIMD3(Float(img[i]), Float(img[i + 1]), Float(img[i + 2]))
                n[g] += 1
            }
        }
        var noto = [Bool](repeating: false, count: gw * gh)
        for g in 0..<(gw * gh) where n[g] > 0 { col[g] /= n[g]; noto[g] = true }
        // allarga i colori noti nelle celle vuote, un anello alla volta
        var giri = 0
        while noto.contains(false) && giri < gw + gh {
            var nuovo = noto, nuovoCol = col
            for y in 0..<gh {
                for x in 0..<gw where !noto[y * gw + x] {
                    var acc = SIMD3<Float>.zero, m: Float = 0
                    for dy in -1...1 {
                        let yy = y + dy
                        guard yy >= 0, yy < gh else { continue }
                        for dx in -1...1 {
                            let xx = (x + dx + gw) % gw          // il panorama si richiude in orizzontale
                            if noto[yy * gw + xx] { acc += col[yy * gw + xx]; m += 1 }
                        }
                    }
                    if m > 0 { nuovoCol[y * gw + x] = acc / m; nuovo[y * gw + x] = true }
                }
            }
            noto = nuovo; col = nuovoCol; giri += 1
        }
        // ammorbidisce le celle riempite
        for _ in 0..<2 {
            var liscio = col
            for y in 0..<gh {
                for x in 0..<gw where n[y * gw + x] == 0 {
                    var acc = SIMD3<Float>.zero, m: Float = 0
                    for dy in -1...1 {
                        let yy = min(max(y + dy, 0), gh - 1)
                        for dx in -1...1 { acc += col[yy * gw + (x + dx + gw) % gw]; m += 1 }
                    }
                    liscio[y * gw + x] = acc / m
                }
            }
            col = liscio
        }
        // riporta sui pixel vuoti, con interpolazione bilineare
        for r in 0..<H {
            let fy = min(max((Float(r) + 0.5) / Float(k) - 0.5, 0), Float(gh - 1))
            let y0 = Int(fy), y1 = min(y0 + 1, gh - 1), ty = fy - Float(y0)
            for c in 0..<W where !pieno[r * W + c] {
                let fx = (Float(c) + 0.5) / Float(k) - 0.5
                let xf = floor(fx), tx = fx - xf
                let x0 = (Int(xf) + gw) % gw, x1 = (x0 + 1) % gw
                let v = (col[y0 * gw + x0] * (1 - tx) + col[y0 * gw + x1] * tx) * (1 - ty)
                      + (col[y1 * gw + x0] * (1 - tx) + col[y1 * gw + x1] * tx) * ty
                let i = (r * W + c) * 4
                img[i] = UInt8(clamping: Int(v.x)); img[i + 1] = UInt8(clamping: Int(v.y))
                img[i + 2] = UInt8(clamping: Int(v.z)); img[i + 3] = 255
            }
        }
    }

    static func immagine(_ bgra: [UInt8], larghezza: Int, altezza: Int) -> CGImage? {
        let info = CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedFirst.rawValue
                                | CGBitmapInfo.byteOrder32Little.rawValue)
        guard let prov = CGDataProvider(data: Data(bgra) as CFData) else { return nil }
        return CGImage(width: larghezza, height: altezza, bitsPerComponent: 8, bitsPerPixel: 32,
                       bytesPerRow: larghezza * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                       bitmapInfo: info, provider: prov, decode: nil, shouldInterpolate: true,
                       intent: .defaultIntent)
    }

    static func salvaJPEG(_ img: CGImage, in url: URL) -> Bool {
        guard let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.jpeg" as CFString, 1, nil)
        else { return false }
        CGImageDestinationAddImage(dest, img, [kCGImageDestinationLossyCompressionQuality: 0.93] as CFDictionary)
        return CGImageDestinationFinalize(dest)
    }
}
