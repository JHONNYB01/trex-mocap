import Foundation
import CoreML
import CoreImage
import CoreVideo
import simd

/// OUR engine: three networks trained by us (ML/codice/corpo.py, mani.py, viso.py) and converted to Core ML.
///   1. CorpoNostro: from the crop of the person (192x256) finds 23 points: 17 for the body + 6 for the feet.
///   2. ManoNostra: from the crop of each hand (192x192) finds the 21 hand points (all the phalanges).
///   3. VisoNostro: from the crop of the face (160x160) finds 68 points (eyes, eyebrows, nose, lips, jawline).
/// The person crop follows the points of the previous frame; if it loses the person, it restarts from the whole image.
/// The networks give 2D points: depth (forward/backward) is derived from how much the bones are foreshortened
/// compared with their maximum length seen recently (Taylor's method, 2000).
final class NostroMotore {
    private let corpo: MLModel?
    private let mano: MLModel?
    private let viso: MLModel?
    var haViso: Bool { viso != nil }
    private var latoMano = 192, latoViso = 160      // crop side, read from the model
    private let ci = CIContext(options: [.cacheIntermediates: false])
    private var riquadro: CGRect? = nil          // pixels, origin at top left
    private var fotogrammi = 0                   // to re-check the whole image every so often
    private var massimi: [String: [(t: Double, l: Float)]] = [:]
    private var scale: [Float] = []              // latest estimates of the person's size in the image
    private var ultimaMano: [String: CGRect] = [:]   // box of each hand in the previous frame

    // COCO order
    static let nomi = ["naso", "occhioL", "occhioR", "orecchioL", "orecchioR",
                       "leftShoulder", "rightShoulder", "leftElbow", "rightElbow", "leftWrist", "rightWrist",
                       "leftHip", "rightHip", "leftKnee", "rightKnee", "leftAnkle", "rightAnkle",
                       "alluceL", "mignoloPiedeL", "talloneL", "alluceR", "mignoloPiedeR", "talloneR"]
    static let dita = ["pollice", "indice", "medio", "anulare", "mignolo"]
    static let scambio = [0, 2, 1, 4, 3, 6, 5, 8, 7, 10, 9, 12, 11, 14, 13, 16, 15, 20, 21, 22, 17, 18, 19]   // left <-> right

    // anti-jitter filter on the points (One Euro), in 0..1 image coordinates
    private var filtriPunti: [String: (OneEuro, OneEuro, Double)] = [:]
    private func liscia(_ nome: String, _ q: CGPoint, W: CGFloat, H: CGFloat, t: Double) -> CGPoint {
        var f = filtriPunti[nome] ?? (OneEuro(minCutoff: 1.5, beta: 8), OneEuro(minCutoff: 1.5, beta: 8), t)
        if t - f.2 > 0.5 { f = (OneEuro(minCutoff: 1.5, beta: 8), OneEuro(minCutoff: 1.5, beta: 8), t) }   // point lost: restart
        let x = f.0.filter(Float(q.x / W), t: t), y = f.1.filter(Float(q.y / H), t: t)
        filtriPunti[nome] = (f.0, f.1, t)
        return CGPoint(x: CGFloat(x) * W, y: CGFloat(y) * H)
    }

    var pronto: Bool { corpo != nil }

    /// `cartella`: where to look for the compiled models (for tests); usually the ones inside the app
    init(cartella: URL? = nil) {
        func carica(_ nome: String) -> MLModel? {
            guard let url = cartella?.appendingPathComponent(nome + ".mlmodelc")
                    ?? Bundle.main.url(forResource: nome, withExtension: "mlmodelc") else { return nil }
            let cfg = MLModelConfiguration()
            cfg.computeUnits = .all
            return try? MLModel(contentsOf: url, configuration: cfg)
        }
        corpo = carica("CorpoNostro")
        mano = carica("ManoNostra")
        viso = carica("VisoNostro")
        func latoIngresso(_ m: MLModel?, _ base: Int) -> Int {
            m?.modelDescription.inputDescriptionsByName["immagine"]?.imageConstraint?.pixelsWide ?? base
        }
        latoMano = latoIngresso(mano, 192)
        latoViso = latoIngresso(viso, 160)
    }

    // MARK: network -> points

    /// Crops `box` (pixels, top-left) from the image, scales it to lato x alto and passes it to the network.
    /// Returns the points in pixels of the original image and the confidence (maximum of the heatmap).
    private func esegui(_ rete: MLModel, immagine: CIImage, H: CGFloat, box: CGRect,
                        lato: Int, alto: Int, specchia: Bool, sigma: Float) -> [(CGPoint, Float)]? {
        // CIImage has its origin at the bottom: convert the box to those coordinates
        let s = CGFloat(lato) / box.width
        var t = CGAffineTransform(translationX: -box.minX, y: -(H - box.maxY)).concatenating(.init(scaleX: s, y: s))
        if specchia { t = t.concatenating(.init(scaleX: -1, y: 1)).concatenating(.init(translationX: CGFloat(lato), y: 0)) }
        let ritaglio = immagine.transformed(by: t).cropped(to: CGRect(x: 0, y: 0, width: lato, height: alto))
        var buf: CVPixelBuffer?
        CVPixelBufferCreate(nil, lato, alto, kCVPixelFormatType_32BGRA,
                            [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &buf)
        guard let buf else { return nil }
        ci.render(ritaglio, to: buf)
        guard let ingresso = try? MLDictionaryFeatureProvider(dictionary: ["immagine": MLFeatureValue(pixelBuffer: buf)]),
              let uscita = try? rete.prediction(from: ingresso),
              let arr = uscita.featureValue(for: "mappe")?.multiArrayValue else { return nil }
        let m = MLShapedArray<Float>(converting: arr)
        let j = m.shape[1], h = m.shape[2], w = m.shape[3]
        var punti: [(CGPoint, Float)] = []
        // DARK method (as in ML/codice/comune.py): heatmap smoothed with a Gaussian, logarithm,
        // second-order Taylor expansion around the maximum -> sub-pixel accurate centre
        let r = Int((3 * sigma).rounded(.up))
        var g = [Float](repeating: 0, count: 2 * r + 1)
        for i in -r...r { g[i + r] = exp(-Float(i * i) / (2 * sigma * sigma)) }
        let gs = g.reduce(0, +); g = g.map { $0 / gs }
        m.withUnsafeShapedBufferPointer { p, _, _ in
            for k in 0..<j {
                let base = k * h * w
                var best = -Float.infinity, bi = 0
                for i in 0..<(h * w) where p[base + i] > best { best = p[base + i]; bi = i }
                let xm = bi % w, ym = bi / w
                let xi = min(max(xm, 1), w - 2), yi = min(max(ym, 1), h - 2)
                func liscio(_ x0: Int, _ y0: Int) -> Float {
                    var acc: Float = 0
                    for dy in -r...r {
                        let yy = min(max(y0 + dy, 0), h - 1)
                        var riga: Float = 0
                        for dx in -r...r { riga += g[dx + r] * p[base + yy * w + min(max(x0 + dx, 0), w - 1)] }
                        acc += g[dy + r] * riga
                    }
                    return log(max(acc, 1e-10))
                }
                var Lv = [[Float]](repeating: [0, 0, 0], count: 3)
                for dy in -1...1 { for dx in -1...1 { Lv[dy + 1][dx + 1] = liscio(xi + dx, yi + dy) } }
                let dx = 0.5 * (Lv[1][2] - Lv[1][0]), dy = 0.5 * (Lv[2][1] - Lv[0][1])
                let dxx = Lv[1][2] - 2 * Lv[1][1] + Lv[1][0], dyy = Lv[2][1] - 2 * Lv[1][1] + Lv[0][1]
                let dxy = 0.25 * (Lv[2][2] - Lv[2][0] - Lv[0][2] + Lv[0][0])
                let det = dxx * dyy - dxy * dxy
                var ox: Float = 0, oy: Float = 0
                if det > 1e-8 && dxx < 0 && dyy < 0 {
                    ox = max(-1, min(1, -(dyy * dx - dxy * dy) / det))
                    oy = max(-1, min(1, -(dxx * dy - dxy * dx) / det))
                }
                var cx = CGFloat((Float(xi) + ox) * 4), cy = CGFloat((Float(yi) + oy) * 4)   // crop pixels
                if specchia { cx = CGFloat(lato) - cx }
                punti.append((CGPoint(x: box.minX + cx / s, y: box.minY + cy / s), best))
            }
        }
        return punti
    }

    // MARK: one frame

    /// how confident the network is: mean of the 13 highest confidences
    private func punteggio(_ q: [(CGPoint, Float)]) -> Float {
        let c = q.map(\.1).sorted(by: >).prefix(13); return c.reduce(0, +) / Float(max(c.count, 1))
    }

    /// Looks for the person: tries several crops (whole frame, vertical strips, smaller crops)
    /// and keeps the one where the network is most confident. Needed when the person is not centred,
    /// is far away, the image is portrait (iPhone) or the box has lost them.
    private func cerca(_ img: CIImage, W: CGFloat, H: CGFloat) -> (CGRect, [(CGPoint, Float)], Float)? {
        guard let corpo else { return nil }
        var candidati: [CGRect] = []
        func agg(_ w: CGFloat, _ cx: CGFloat, _ cy: CGFloat) {
            candidati.append(CGRect(x: cx - w / 2, y: cy - w / 0.75 / 2, width: w, height: w / 0.75))
        }
        agg(max(W, H * 0.75), W / 2, H / 2)                       // the whole image
        for (scala, passi) in [(CGFloat(1.0), 5), (0.6, 5)] {      // strips as tall as the image, then smaller ones
            let w = min(H * 0.75 * scala, W)
            for i in 0..<passi {
                let cx = w / 2 + (W - w) * CGFloat(i) / CGFloat(max(passi - 1, 1))
                if scala == 1 { agg(w, cx, H / 2) }
                else { for cy in [H * 0.35, H * 0.65] { agg(w, cx, cy) } }
            }
        }
        var migliore: (CGRect, [(CGPoint, Float)], Float)? = nil
        for c in candidati {
            guard let q = esegui(corpo, immagine: img, H: H, box: c, lato: 192, alto: 256, specchia: false, sigma: 2)
            else { continue }
            let v = punteggio(q)
            if migliore == nil || v > migliore!.2 { migliore = (c, q, v) }
        }
        return migliore
    }

    func analizza(_ pixels: CVPixelBuffer, tempo: Double) -> (BodySample?, [String: CGPoint]) {
        guard let corpo else { return (nil, [:]) }
        let W = CGFloat(CVPixelBufferGetWidth(pixels)), H = CGFloat(CVPixelBufferGetHeight(pixels))
        let img = CIImage(cvPixelBuffer: pixels)
        // if the person hasn't been found yet, look for them: try several crops (whole frame,
        // vertical strips, smaller crops) and keep the one where the network is most confident.
        // Needed when the person is not centred, is far away or the image is portrait (iPhone).
        fotogrammi += 1
        var box: CGRect
        var p1: [(CGPoint, Float)]
        if let r = riquadro, let q = esegui(corpo, immagine: img, H: H, box: r, lato: 192, alto: 256, specchia: false, sigma: 2),
           punteggio(q) > 0.35 {
            box = r; p1 = q
            // every 20 frames re-check the whole image: if a new crop is clearly
            // better (for example the box had lost the legs) switch to it
            if fotogrammi % 20 == 0, let m = cerca(img, W: W, H: H), m.2 > punteggio(q) + 0.08 {
                box = m.0; p1 = m.1
            }
        } else {
            // person not found yet, or the box lost them: search the whole image
            guard let m = cerca(img, W: W, H: H), m.2 > 0.3 else { riquadro = nil; return (nil, [:]) }
            box = m.0; p1 = m.1
        }
        // the network also looks at the mirrored person (left and right swapped) and the results are averaged,
        // weighted by confidence: it's the same method used to measure accuracy
        var pts = p1
        if let p2 = esegui(corpo, immagine: img, H: H, box: box, lato: 192, alto: 256, specchia: true, sigma: 2) {
            for j in 0..<pts.count {
                let a = p1[j], b = p2[Self.scambio[j]]
                let wa = CGFloat(max(a.1, 1e-3)), wb = CGFloat(max(b.1, 1e-3))
                pts[j] = (CGPoint(x: (a.0.x * wa + b.0.x * wb) / (wa + wb), y: (a.0.y * wa + b.0.y * wb) / (wa + wb)),
                          (a.1 + b.1) / 2)
            }
        }

        var p: [String: CGPoint] = [:]          // pixels
        for (i, (q, c)) in pts.enumerated() where c > (i >= 13 ? 0.3 : 0.2) {
            p[Self.nomi[i]] = liscia(Self.nomi[i], q, W: W, H: H, t: tempo)
        }

        // box for the next frame (as in training: 3:4 aspect ratio, enlarged)
        if p.count >= 6 {
            let xs = p.values.map(\.x), ys = p.values.map(\.y)
            var r = CGRect(x: xs.min()!, y: ys.min()!, width: xs.max()! - xs.min()!, height: ys.max()! - ys.min()!)
            r = r.insetBy(dx: -r.width * 0.2, dy: -r.height * 0.15)
            let cx = r.midX, cy = r.midY
            var w = r.width, h = r.height
            if w > h * 0.75 { h = w / 0.75 } else { w = h * 0.75 }
            w *= 1.25; h *= 1.25
            var nuovo = CGRect(x: cx - w / 2, y: cy - h / 2, width: w, height: h)
            if let vecchio = riquadro {
                // at most 5% smaller per frame, and smoothed movements
                let wMin = vecchio.width * 0.95
                if nuovo.width < wMin { nuovo = nuovo.insetBy(dx: (nuovo.width - wMin) / 2, dy: (nuovo.width - wMin) / 0.75 / 2) }
                let a: CGFloat = 0.5
                nuovo = CGRect(x: vecchio.minX + (nuovo.minX - vecchio.minX) * a, y: vecchio.minY + (nuovo.minY - vecchio.minY) * a,
                               width: vecchio.width + (nuovo.width - vecchio.width) * a,
                               height: vecchio.height + (nuovo.height - vecchio.height) * a)
            }
            riquadro = nuovo
        } else {
            riquadro = nil
            return (nil, [:])
        }
        guard let lh = p["leftHip"], let rh = p["rightHip"], let ls = p["leftShoulder"], let rs = p["rightShoulder"]
        else { return (nil, normalizzati(p, W: W, H: H)) }

        // ---- from 2D to 3D: x to the right in the image (= your left), y up, z towards the camera
        func v(_ q: CGPoint) -> SIMD3<Float> { SIMD3(Float(q.x / H), Float(1 - q.y / H), 0) }
        // Size of the person in the image, so as not to depend on zoom: each bone says
        // "the person is at least length / proportion tall"; the least foreshortened bone wins.
        // Average proportions relative to body height.
        let proporzioni: [(String, String, Float)] = [
            ("leftShoulder", "rightShoulder", 0.21), ("leftHip", "rightHip", 0.13),
            ("leftShoulder", "leftElbow", 0.17), ("rightShoulder", "rightElbow", 0.17),
            ("leftElbow", "leftWrist", 0.15), ("rightElbow", "rightWrist", 0.15),
            ("leftHip", "leftKnee", 0.24), ("rightHip", "rightKnee", 0.24),
            ("leftKnee", "leftAnkle", 0.24), ("rightKnee", "rightAnkle", 0.24)]
        let busto = SIMD2(Float((ls.x + rs.x - lh.x - rh.x) / 2 / H), Float((ls.y + rs.y - lh.y - rh.y) / 2 / H))
        var stima = simd_length(busto) / 0.30   // torso
        for (a, b, r) in proporzioni {
            if let qa = p[a], let qb = p[b] { stima = max(stima, simd_length(SIMD2(v(qa).x - v(qb).x, v(qa).y - v(qb).y)) / r) }
        }
        scale.append(stima); if scale.count > 3 { scale.removeFirst() }
        let scala = max(scale.sorted()[scale.count / 2], 1e-4)        // median: no jumps
        /// true bone length: personal proportion (learned over the last 8 s) times the current size
        func lunghezzaMax(_ nome: String, _ l0: Float) -> Float {
            let l = l0 / scala
            var h = massimi[nome] ?? []
            h.append((tempo, l))
            h.removeAll { tempo - $0.t > 8 }
            massimi[nome] = h
            let ord = h.map(\.l).sorted()
            return (ord.isEmpty ? l : ord[min(ord.count - 1, Int(Float(ord.count) * 0.9))]) * scala
        }
        /// moves `b` to the right distance from `a`: the part missing in the image is depth
        func prof(_ nome: String, _ a: SIMD3<Float>, _ b2: CGPoint, verso: Float) -> SIMD3<Float> {
            var b = v(b2); b.z = a.z
            let d = b - a
            let l = simd_length(SIMD2(d.x, d.y))
            let L = lunghezzaMax(nome, l)
            b.z = a.z + verso * sqrt(max(0, L * L - l * l))
            return b
        }

        var s = BodySample()
        let root = (v(lh) + v(rh)) / 2
        s.j["root"] = root
        let cs2 = CGPoint(x: (ls.x + rs.x) / 2, y: (ls.y + rs.y) / 2)
        let cs = prof("busto", root, cs2, verso: 1)            // bending forward = shoulders towards the camera
        s.j["centerShoulder"] = cs
        s.j["spine"] = (root + cs) / 2
        // shoulders and hips: if the width shrinks you are turning; the nose tells which way
        let giro: Float = {
            guard let n = p["naso"] else { return 1 }
            return Float(n.x) > Float(cs2.x) ? 1 : -1          // nose towards your left
        }()
        func coppia(_ nome: String, _ a: CGPoint, _ b: CGPoint, centro: SIMD3<Float>) -> (SIMD3<Float>, SIMD3<Float>) {
            let va = v(a), vb = v(b)
            let l = simd_length(SIMD2(va.x - vb.x, va.y - vb.y))
            let L = lunghezzaMax(nome, l)
            let dz = 0.5 * sqrt(max(0, L * L - l * l)) * giro
            var A = va, B = vb
            A.z = centro.z - dz; B.z = centro.z + dz           // turning left brings the right shoulder forward
            return (A, B)
        }
        let (lsJ, rsJ) = coppia("spalle", ls, rs, centro: cs)
        let (lhJ, rhJ) = coppia("fianchi", lh, rh, centro: root)
        s.j["leftShoulder"] = lsJ; s.j["rightShoulder"] = rsJ
        s.j["leftHip"] = lhJ; s.j["rightHip"] = rhJ

        for (lato, pre) in [("L", "left"), ("R", "right")] {
            let sh = s.j[pre + "Shoulder"]!, hip = s.j[pre + "Hip"]!
            if let e = p[pre + "Elbow"] {
                let el = prof("braccio" + lato, sh, e, verso: 1)  // arms: they usually go forward
                s.j[pre + "Elbow"] = el
                if let w = p[pre + "Wrist"] { s.j[pre + "Wrist"] = prof("avambraccio" + lato, el, w, verso: 1) }
            }
            // foot: angle between shin (knee -> ankle) and foot (heel -> big toe), in the image
            if let k = p[pre + "Knee"], let a = p[pre + "Ankle"], let tl = p["tallone" + lato], let al = p["alluce" + lato] {
                let s1 = atan2(Float(a.y - k.y), Float(a.x - k.x))
                let s2 = atan2(Float(al.y - tl.y), Float(al.x - tl.x))
                var d = (s2 - s1) * 180 / .pi
                while d > 180 { d -= 360 }
                while d < -180 { d += 360 }
                s.extra["piede" + lato] = abs(d)          // 90 = foot at a right angle to the leg
            }
            if let k = p[pre + "Knee"] {
                let kn = prof("coscia" + lato, hip, k, verso: 1)  // knee forward
                s.j[pre + "Knee"] = kn
                if let a = p[pre + "Ankle"] { s.j[pre + "Ankle"] = prof("stinco" + lato, kn, a, verso: -1) } // foot backward
            }
        }

        // ---- head: from the nose relative to the ears/eyes
        let oL = p["orecchioL"] ?? p["occhioL"], oR = p["orecchioR"] ?? p["occhioR"]
        if let n = p["naso"], let a = oL, let b = oR {
            let mid = CGPoint(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2)
            let larg = Float(hypot(a.x - b.x, a.y - b.y) / H)
            let L = lunghezzaMax("testa", larg)
            if L > 1e-4 {
                let yaw = asin(max(-1, min(1, Float(n.x - mid.x) / H.f / (0.5 * L))))
                s.faceYaw = yaw
                let pitch = asin(max(-1, min(1, Float(n.y - mid.y) / H.f / (0.6 * L))))
                let roll = atan2(Float(a.y - b.y), Float(a.x - b.x))      // left ear lower = tilting left
                s.headAngles = SIMD2(pitch * 180 / .pi, roll * 180 / .pi)
            }
            s.j["centerHead"] = v(mid)
            s.j["topHead"] = v(mid) + simd_normalize(v(mid) - cs) * L
        }
        s.rootImageX = Float(((lh.x + rh.x) / 2) / W)

        // ---- hands: crop around the wrist, in the direction of the forearm
        var tutti = normalizzati(p, W: W, H: H)
        if let mano {
            for (lato, pre) in [("L", "left"), ("R", "right")] {
                guard let e = p[pre + "Elbow"], let w = p[pre + "Wrist"] else { continue }
                let fx = w.x - e.x, fy = w.y - e.y
                let avamb = hypot(fx, fy)
                guard avamb > 8 else { continue }
                // sizes chosen by trying them on thousands of test hands (ML/codice/prova_mani_app.py)
                let c = CGPoint(x: w.x + 0.33 * fx, y: w.y + 0.33 * fy)
                let lato2 = avamb * 1.2
                let hb = CGRect(x: c.x - lato2 / 2, y: c.y - lato2 / 2, width: lato2, height: lato2)
                // the network only knows right hands: the left one is mirrored
                func passa(_ b: CGRect) -> [(CGPoint, Float)]? {
                    esegui(mano, immagine: img, H: H, box: b, lato: latoMano, alto: latoMano, specchia: lato == "L", sigma: 1.5)
                }
                // 1st pass: from the hand box of the previous frame, if any; otherwise from the forearm
                let partenza = ultimaMano[lato].flatMap { hypot($0.midX - w.x, $0.midY - w.y) < avamb * 1.2 ? $0 : nil } ?? hb
                guard var hp = passa(partenza) else { ultimaMano[lato] = nil; continue }
                var buoni = hp.filter { $0.1 > 0.08 }.count
                // 2nd pass: box centred on the hand found (confidence-weighted mean);
                // kept only if the network is more confident than before
                func media(_ q: [(CGPoint, Float)]) -> Float { q.map(\.1).reduce(0, +) / Float(max(q.count, 1)) }
                if buoni >= 10 {
                    let pesi = hp.map { max($0.1, 0) + 1e-6 }, tot = pesi.reduce(0, +)
                    let c0 = CGPoint(x: zip(hp, pesi).map { $0.0.0.x * CGFloat($0.1) }.reduce(0, +) / CGFloat(tot),
                                     y: zip(hp, pesi).map { $0.0.0.y * CGFloat($0.1) }.reduce(0, +) / CGFloat(tot))
                    let mediana = hp.map(\.1).sorted()[hp.count / 2]
                    let q = hp.filter { $0.1 > mediana }.map(\.0)
                    if q.count >= 3 {
                        let ampio = max(q.map(\.x).max()! - q.map(\.x).min()!, q.map(\.y).max()! - q.map(\.y).min()!)
                        let l2 = max(ampio * 1.4, avamb * 0.4)
                        let nb = CGRect(x: c0.x - l2 / 2, y: c0.y - l2 / 2, width: l2, height: l2)
                        if let hp2 = passa(nb), media(hp2) > media(hp) {
                            hp = hp2; buoni = hp2.filter { $0.1 > 0.08 }.count; ultimaMano[lato] = nb
                        }
                    }
                }
                guard buoni >= 12 else { ultimaMano[lato] = nil; continue }
                let polso = hp[0].0
                tutti["mano.\(lato).polso"] = CGPoint(x: polso.x / W, y: polso.y / H)
                var curl: [String: Float] = [:]
                for (f, nome) in Self.dita.enumerated() {
                    let q = (0..<4).map { hp[1 + f * 4 + $0] }
                    for (i, (pt, c)) in q.enumerated() where c > 0.08 {
                        let ps = liscia("mano.\(lato).\(nome).\(i)", pt, W: W, H: H, t: tempo)
                        tutti["mano.\(lato).\(nome).\(i)"] = CGPoint(x: ps.x / W, y: ps.y / H)
                    }
                    if nome != "pollice" {
                        let palmo = hypot(q[0].0.x - polso.x, q[0].0.y - polso.y)
                        if palmo > 2 {
                            let r = Float(hypot(q[3].0.x - polso.x, q[3].0.y - polso.y) / palmo)
                            curl[nome] = max(0, min(1, (1.85 - r) / 0.8))
                        }
                    }
                }
                if let i = curl["indice"] { s.curl["dita1" + lato] = i }
                let resto = ["medio", "anulare", "mignolo"].compactMap { curl[$0] }
                if !resto.isEmpty { s.curl["dita2" + lato] = resto.reduce(0, +) / Float(resto.count) }
            }
        }
        // ---- face: crop around the nose, as big as the distance between the ears
        if let viso, let n = p["naso"] {
            var lato: CGFloat = 0
            if let a = p["orecchioL"], let b = p["orecchioR"] { lato = hypot(a.x - b.x, a.y - b.y) * 1.25 }
            if let a = p["occhioL"], let b = p["occhioR"] { lato = max(lato, hypot(a.x - b.x, a.y - b.y) * 2.6) }
            if lato > 12 {
                lato *= 1.25
                let vb = CGRect(x: n.x - lato / 2, y: n.y - lato * 0.45, width: lato, height: lato)
                if let vp = esegui(viso, immagine: img, H: H, box: vb, lato: latoViso, alto: latoViso, specchia: false, sigma: 1.5),
                   vp.filter({ $0.1 > 0.12 }).count >= 40 {
                    for (i, (q, c)) in vp.enumerated() where c > 0.1 {
                        let ps = liscia("viso.\(i)", q, W: W, H: H, t: tempo)
                        tutti["viso.\(i)"] = CGPoint(x: ps.x / W, y: ps.y / H)
                    }
                    for i in 48..<60 { tutti["bocca.\(i - 48)"] = CGPoint(x: vp[i].0.x / W, y: vp[i].0.y / H) }
                    // mouth opening: inner lips (upper 61-63, lower 65-67) / face height
                    let su = [61, 62, 63].map { vp[$0].0.y }.reduce(0, +) / 3
                    let giu = [65, 66, 67].map { vp[$0].0.y }.reduce(0, +) / 3
                    let altezza = vp[8].0.y - (vp[19].0.y + vp[24].0.y) / 2     // chin - eyebrows
                    if altezza > 4 { s.mouthRatio = Float(max(0, giu - su) / altezza) }
                }
            }
        }
        // names used when drawing the skeleton
        tutti["root"] = CGPoint(x: (lh.x + rh.x) / 2 / W, y: (lh.y + rh.y) / 2 / H)
        tutti["centerShoulder"] = CGPoint(x: cs2.x / W, y: cs2.y / H)
        tutti["spine"] = CGPoint(x: (tutti["root"]!.x + tutti["centerShoulder"]!.x) / 2,
                                 y: (tutti["root"]!.y + tutti["centerShoulder"]!.y) / 2)
        if let a = oL, let b = oR {
            let mid = CGPoint(x: (a.x + b.x) / 2 / W, y: (a.y + b.y) / 2 / H)
            tutti["centerHead"] = mid
            let su = CGPoint(x: mid.x - tutti["centerShoulder"]!.x, y: mid.y - tutti["centerShoulder"]!.y)
            tutti["topHead"] = CGPoint(x: mid.x + su.x * 0.5, y: mid.y + su.y * 0.5)
        }
        return (s, tutti)
    }

    private func normalizzati(_ p: [String: CGPoint], W: CGFloat, H: CGFloat) -> [String: CGPoint] {
        p.mapValues { CGPoint(x: $0.x / W, y: $0.y / H) }
    }
}

private extension CGFloat { var f: Float { Float(self) } }
private extension Float { func sign() -> Float { self > 0 ? 1 : (self < 0 ? -1 : 0) } }
