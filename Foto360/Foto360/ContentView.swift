import SwiftUI
import AVFoundation
import simd

@main
struct Foto360App: App {
    var body: some Scene {
        WindowGroup { ContentView() }
    }
}

struct ContentView: View {
    @StateObject private var c = Cattura()

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            switch c.fase {
            case .avvio:
                ProgressView().tint(.white)
            case .pronto, .scatto:
                mirino
            case .unione(let p):
                VStack(spacing: 16) {
                    ProgressView(value: p).tint(.white).frame(width: 240)
                    Text("Unisco le foto… \(Int(p * 100))%").foregroundStyle(.white)
                }
            case .finito(let url):
                Finito(url: url) { c.ricomincia() }
            case .errore(let msg):
                VStack(spacing: 16) {
                    Text(msg).foregroundStyle(.white).multilineTextAlignment(.center)
                    Button("Riprova") { c.ricomincia() }.buttonStyle(.borderedProminent)
                }.padding()
            }
        }
        .task { await c.avvia() }
    }

    private var mirino: some View {
        GeometryReader { geo in
            ZStack {
                Anteprima(sessione: c.sessione).ignoresSafeArea()
                Guida(c: c, dimensione: geo.size).ignoresSafeArea().allowsHitTesting(false)
                if c.lampo { Color.white.opacity(0.35).ignoresSafeArea() }
                VStack {
                    istruzioni
                    Spacer()
                    comandi
                }
                .padding()
            }
        }
    }

    private var istruzioni: some View {
        let testo: String
        if c.fase == .pronto {
            testo = "In piedi al centro della stanza, telefono in verticale davanti al petto. Il telefono deve restare sempre nello stesso punto: sei tu che gli giri intorno, stando sempre dietro di lui. Punta una zona con luce media e premi Inizia."
        } else if !c.fermo {
            testo = "Più piano… tieni fermo il telefono"
        } else {
            testo = "Porta il cerchio sul pallino giallo e aspetta la vibrazione. Il telefono resta nello stesso punto: giraci intorno con i piedi, senza allungare le braccia."
        }
        return Text(testo)
            .font(.callout)
            .foregroundStyle(.white)
            .padding(12)
            .background(.black.opacity(0.55), in: RoundedRectangle(cornerRadius: 12))
    }

    private var comandi: some View {
        HStack {
            if c.fase == .pronto {
                Button("Inizia") { c.inizia() }
                    .buttonStyle(.borderedProminent).controlSize(.large)
            } else {
                Text("\(c.fatti.count) / \(c.bersagli.count)")
                    .font(.title3.monospacedDigit()).foregroundStyle(.white)
                    .padding(10).background(.black.opacity(0.55), in: Capsule())
                Spacer()
                Button("Annulla") { c.ricomincia() }.buttonStyle(.bordered).tint(.white)
                Button("Unisci ora") { c.unisci() }
                    .buttonStyle(.borderedProminent)
                    .disabled(c.fatti.count < 3)
            }
        }
    }
}

/// Pallini da inquadrare, disegnati dove si trovano davvero nella stanza.
struct Guida: View {
    @ObservedObject var c: Cattura
    let dimensione: CGSize

    var body: some View {
        Canvas { ctx, size in
            let w = CGFloat(c.larghezza), h = CGFloat(c.altezza)
            let scala = max(size.width / w, size.height / h)      // come l'anteprima (riempie lo schermo)
            let dx = (size.width - w * scala) / 2, dy = (size.height - h * scala) / 2
            let prossimo = c.fase == .scatto ? c.prossimo : nil
            for (i, b) in c.bersagli.enumerated() {
                guard let p = Geometria.proietta(b, orientamento: c.orientamento, fuoco: c.fuoco,
                                                 larghezza: c.larghezza, altezza: c.altezza) else { continue }
                let pt = CGPoint(x: dx + CGFloat(p.x) * scala, y: dy + CGFloat(p.y) * scala)
                guard pt.x > -40, pt.y > -40, pt.x < size.width + 40, pt.y < size.height + 40 else { continue }
                if c.fatti.contains(i) {
                    ctx.fill(Path(ellipseIn: CGRect(x: pt.x - 5, y: pt.y - 5, width: 10, height: 10)),
                             with: .color(.green.opacity(0.7)))
                } else if i == prossimo {
                    ctx.fill(Path(ellipseIn: CGRect(x: pt.x - 16, y: pt.y - 16, width: 32, height: 32)),
                             with: .color(.yellow))
                } else {
                    ctx.stroke(Path(ellipseIn: CGRect(x: pt.x - 11, y: pt.y - 11, width: 22, height: 22)),
                               with: .color(.white.opacity(0.85)), lineWidth: 2)
                }
            }
            // mirino al centro
            let m = CGPoint(x: size.width / 2, y: size.height / 2)
            ctx.stroke(Path(ellipseIn: CGRect(x: m.x - 26, y: m.y - 26, width: 52, height: 52)),
                       with: .color(c.fermo ? .white : .orange), lineWidth: 3)
            // freccia verso il prossimo pallino se è fuori dallo schermo
            if let i = prossimo {
                let p = Geometria.proietta(c.bersagli[i], orientamento: c.orientamento, fuoco: c.fuoco,
                                           larghezza: c.larghezza, altezza: c.altezza)
                let pt = p.map { CGPoint(x: dx + CGFloat($0.x) * scala, y: dy + CGFloat($0.y) * scala) }
                if pt == nil || !CGRect(origin: .zero, size: size).insetBy(dx: 20, dy: 60).contains(pt!) {
                    let locale = c.orientamento.inverse.act(c.bersagli[i])
                    let ang = atan2(CGFloat(-locale.y), CGFloat(locale.x))
                    let r: CGFloat = 70
                    let punta = CGPoint(x: m.x + cos(ang) * r, y: m.y + sin(ang) * r)
                    var freccia = Path()
                    freccia.move(to: CGPoint(x: m.x + cos(ang) * 34, y: m.y + sin(ang) * 34))
                    freccia.addLine(to: punta)
                    freccia.move(to: punta)
                    freccia.addLine(to: CGPoint(x: punta.x - cos(ang - 0.5) * 16, y: punta.y - sin(ang - 0.5) * 16))
                    freccia.move(to: punta)
                    freccia.addLine(to: CGPoint(x: punta.x - cos(ang + 0.5) * 16, y: punta.y - sin(ang + 0.5) * 16))
                    ctx.stroke(freccia, with: .color(.yellow), lineWidth: 4)
                }
            }
        }
    }
}

struct Anteprima: UIViewRepresentable {
    let sessione: AVCaptureSession
    final class Vista: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
        var anteprima: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }
    }
    func makeUIView(context: Context) -> Vista {
        let v = Vista()
        v.anteprima.session = sessione
        v.anteprima.videoGravity = .resizeAspectFill
        if let conn = v.anteprima.connection, conn.isVideoRotationAngleSupported(90) {
            conn.videoRotationAngle = 90
        }
        return v
    }
    func updateUIView(_ v: Vista, context: Context) {
        if let conn = v.anteprima.connection, conn.isVideoRotationAngleSupported(90), conn.videoRotationAngle != 90 {
            conn.videoRotationAngle = 90
        }
    }
}

struct Finito: View {
    let url: URL
    let nuovo: () -> Void

    var body: some View {
        VStack(spacing: 20) {
            Text("Panorama pronto").font(.title2.bold()).foregroundStyle(.white)
            if let img = UIImage(contentsOfFile: url.path) {
                Image(uiImage: img).resizable().aspectRatio(2, contentMode: .fit)
                    .clipShape(RoundedRectangle(cornerRadius: 10))
            }
            Text("Mandalo al Mac con AirDrop. Lo trovi anche nell'app File → Sul mio iPhone → Foto 360.")
                .font(.callout).foregroundStyle(.white.opacity(0.8)).multilineTextAlignment(.center)
            ShareLink(item: url) {
                Label("Condividi / AirDrop", systemImage: "square.and.arrow.up")
            }
            .buttonStyle(.borderedProminent).controlSize(.large)
            Button("Nuovo panorama", action: nuovo).buttonStyle(.bordered).tint(.white)
        }
        .padding()
    }
}
