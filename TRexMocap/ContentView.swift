import SwiftUI
import AVFoundation

@main
struct TRexMocapApp: App {
    @StateObject private var model = AppModel()

    var body: some Scene {
        WindowGroup("T-rex Mocap") {
            ContentView()
                .environmentObject(model)
                .frame(minWidth: 1000, minHeight: 600)
                .onAppear { model.startUp() }
        }
    }
}

// MARK: - le ossa del T-rex proiettate sul tuo corpo

struct SkeletonOverlay: View {
    let points: [String: CGPoint]
    let ok: Bool
    var labels = true

    /// ogni tratto del tuo corpo -> osso del T-rex che muove (nome, colore)
    static let parts: [(String, String, String, Color)] = [
        ("root", "spine", "Colonna", .yellow),
        ("spine", "centerShoulder", "", .yellow),
        ("centerShoulder", "centerHead", "Collo", .orange),
        ("centerHead", "topHead", "Testa", .orange),
        ("leftShoulder", "rightShoulder", "", .yellow),
        ("leftShoulder", "leftElbow", "Braccio.L", .cyan),
        ("leftElbow", "leftWrist", "Avambraccio.L", .cyan),
        ("rightShoulder", "rightElbow", "Braccio.R", .mint),
        ("rightElbow", "rightWrist", "Avambraccio.R", .mint),
        ("leftHip", "rightHip", "Bacino → coda", .purple),
        ("leftHip", "leftKnee", "Coscia.L", .blue),
        ("leftKnee", "leftAnkle", "Stinco + piede.L", .blue),
        ("rightHip", "rightKnee", "Coscia.R", .pink),
        ("rightKnee", "rightAnkle", "Stinco + piede.R", .pink),
    ]

    var body: some View {
        Canvas { ctx, size in
            // il video è a specchio: anche i punti, ma le scritte restano leggibili
            func p(_ n: String) -> CGPoint? {
                guard let q = points[n] else { return nil }
                return CGPoint(x: (1 - q.x) * size.width, y: q.y * size.height)
            }
            func line(_ a: CGPoint, _ b: CGPoint, _ c: Color, _ w: CGFloat) {
                var path = Path(); path.move(to: a); path.addLine(to: b)
                ctx.stroke(path, with: .color(c), style: StrokeStyle(lineWidth: w, lineCap: .round))
            }
            func label(_ t: String, at q: CGPoint, _ c: Color) {
                guard labels, !t.isEmpty else { return }
                let text = Text(t).font(.system(size: 12, weight: .semibold)).foregroundColor(.white)
                let r = ctx.resolve(text)
                let s = r.measure(in: size)
                let box = CGRect(x: q.x + 8, y: q.y - s.height / 2 - 2, width: s.width + 8, height: s.height + 4)
                ctx.fill(Path(roundedRect: box, cornerRadius: 4), with: .color(c.opacity(0.85)))
                ctx.draw(r, at: CGPoint(x: box.midX, y: box.midY))
            }

            for (a, b, name, c) in Self.parts {
                guard let pa = p(a), let pb = p(b) else { continue }
                line(pa, pb, ok ? c : .gray, 5)
                label(name, at: CGPoint(x: (pa.x + pb.x) / 2, y: (pa.y + pb.y) / 2), c)
            }

            // bocca -> mascella
            let lips = (0..<40).compactMap { p("bocca.\($0)") }
            if lips.count > 2 {
                var path = Path(); path.addLines(lips); path.closeSubpath()
                ctx.stroke(path, with: .color(.red), lineWidth: 2)
                if let right = lips.max(by: { $0.x < $1.x }) { label("Mascella", at: right, .red) }
            }

            // mani -> dita del T-rex
            for side in ["L", "R"] {
                guard let w = p("mano.\(side).polso") else { continue }
                for (f, _) in PoseEngine.fingers {
                    var prev = w
                    for i in 0..<4 {
                        guard let q = p("mano.\(side).\(f).\(i)") else { break }
                        let c: Color = f == "indice" ? .green : (f == "pollice" ? .gray : .teal)
                        line(prev, q, c, 2)
                        prev = q
                    }
                }
                label("DitoMano.\(side)", at: w, .teal)
            }

            // piedi (nostra rete): caviglia -> tallone, alluce, mignolo
            for (side, pre) in [("L", "left"), ("R", "right")] {
                guard let a = p(pre + "Ankle") else { continue }
                for n in ["tallone", "alluce", "mignoloPiede"] {
                    if let q = p(n + side) { line(a, q, .orange, 3) }
                }
                if let q = p("alluce" + side) { label("Dita piede.\(side)", at: q, .orange) }
            }
            // viso (nostra rete): 68 punti
            for i in 0..<68 {
                guard let q = p("viso.\(i)") else { continue }
                ctx.fill(Path(ellipseIn: CGRect(x: q.x - 1.5, y: q.y - 1.5, width: 3, height: 3)), with: .color(.cyan))
            }

            for (n, _) in points where !n.hasPrefix("bocca") && !n.hasPrefix("mano") && !n.hasPrefix("viso") {
                guard let q = p(n) else { continue }
                ctx.fill(Path(ellipseIn: CGRect(x: q.x - 4, y: q.y - 4, width: 8, height: 8)), with: .color(.white))
            }
        }
        .allowsHitTesting(false)
    }
}

// MARK: - finestra principale

struct ContentView: View {
    @EnvironmentObject var model: AppModel

    static let labels: [String: String] = [
        "jaw": "Bocca", "headYaw": "Testa: gira", "headPitch": "Testa: su/giù",
        "headRoll": "Testa: inclina", "torsoPitch": "Busto: avanti",
        "torsoSide": "Busto: di lato", "torsoTwist": "Busto: ruota",
        "bodyYaw": "Corpo: gira", "sway": "Fianchi: sposta",
        "hipFlexL": "Gamba sx: avanti", "hipAbdL": "Gamba sx: apre", "kneeL": "Ginocchio sx",
        "hipFlexR": "Gamba dx: avanti", "hipAbdR": "Gamba dx: apre", "kneeR": "Ginocchio dx",
        "shFlexL": "Braccio sx: avanti", "shAbdL": "Braccio sx: apre", "elbowL": "Gomito sx",
        "shFlexR": "Braccio dx: avanti", "shAbdR": "Braccio dx: apre", "elbowR": "Gomito dx",
        "dita1L": "Mano sx: indice", "dita2L": "Mano sx: altre dita",
        "dita1R": "Mano dx: indice", "dita2R": "Mano dx: altre dita",
    ]

    var body: some View {
        HStack(spacing: 0) {
            videoArea
            Divider()
            sidePanel.frame(width: 320)
        }
    }

    private var videoArea: some View {
        ZStack {
            Color.black
            if model.cameraAllowed == false {
                Text("La webcam non è autorizzata.\nImpostazioni di Sistema → Privacy e sicurezza → Fotocamera → attiva T-rex Mocap.")
                    .multilineTextAlignment(.center).foregroundStyle(.white).padding()
            } else {
                ZStack {
                    if let f = model.frame {
                        Image(decorative: f, scale: 1).resizable()
                            .scaleEffect(x: -1, y: 1)   // a specchio, come guardarsi allo specchio
                    }
                    SkeletonOverlay(points: model.points2D, ok: model.tracking, labels: model.showLabels)
                }
                .aspectRatio(model.videoAspect, contentMode: .fit)
                .overlay(alignment: .bottomTrailing) {
                    if let sf = model.sideFrame {
                        ZStack {
                            Image(decorative: sf, scale: 1).resizable().scaleEffect(x: -1, y: 1)
                            SkeletonOverlay(points: model.sidePoints, ok: model.sideTracking, labels: false)
                        }
                        .aspectRatio(model.sideAspect, contentMode: .fit)
                        .frame(width: 280)
                        .overlay(alignment: .topLeading) {
                            Text("Vista laterale").font(.caption.bold()).foregroundStyle(.white)
                                .padding(4).background(.black.opacity(0.6))
                        }
                        .border(model.fusionActive ? Color.green : Color.orange, width: 2)
                        .padding(12)
                    }
                }
                if let c = model.countdown {
                    Text(c == 0 ? "Fermo!" : "\(c)")
                        .font(.system(size: 140, weight: .bold)).foregroundStyle(.white)
                        .shadow(radius: 10)
                }
            }
        }
    }

    private var sidePanel: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text("T-rex Mocap").font(.title2.bold())

                Picker("Webcam", selection: $model.selectedCameraID) {
                    ForEach(model.cameras, id: \.uniqueID) { Text($0.localizedName).tag($0.uniqueID) }
                }

                Picker("Camera laterale", selection: $model.sideCameraID) {
                    Text("Nessuna").tag("")
                    ForEach(model.cameras.filter { $0.uniqueID != model.selectedCameraID }, id: \.uniqueID) {
                        Text($0.localizedName).tag($0.uniqueID)
                    }
                }
                HStack(alignment: .top) {
                    if model.sideCameraID.isEmpty {
                        Text("Per più precisione: metti l'iPhone di lato (a 90°, a 2–3 m). Con Continuity Camera compare qui come webcam.")
                            .font(.callout).foregroundStyle(.secondary)
                    } else {
                        Circle().fill(model.fusionActive ? .green : .orange).frame(width: 10, height: 10).padding(.top, 5)
                        Text(model.fusionActive ? "Due camere unite: profondità più precisa"
                             : (!model.sideTracking ? "La camera laterale non ti vede tutto"
                                : (model.sideAligned ? "Allineata, in attesa…" : "Premi Calibra per allineare le due camere")))
                            .font(.callout)
                        Spacer()
                        Text("\(Int(model.sideFps)) fps").foregroundStyle(.secondary).monospacedDigit()
                    }
                }
                Button("Aggiorna elenco camere") { model.refreshCameras() }.controlSize(.small)

                HStack {
                    Circle().fill(model.tracking ? .green : .orange).frame(width: 10, height: 10)
                    Text(model.tracking ? "Ti vedo" : "Non ti vedo tutto: allontanati")
                    Spacer()
                    Text("\(Int(model.fps)) fps").foregroundStyle(.secondary).monospacedDigit()
                }
                Toggle("Mostra i nomi delle ossa del T-rex", isOn: $model.showLabels)

                GroupBox("Motore") {
                    VStack(alignment: .leading, spacing: 6) {
                        Picker("Chi trova il corpo", selection: $model.usaNostra) {
                            Text("La nostra rete").tag(true)
                            Text("Apple Vision").tag(false)
                        }
                        .pickerStyle(.segmented)
                        .disabled(!model.nostraDisponibile)
                        Text(model.nostraDisponibile
                             ? (model.usaNostra
                                ? "Corpo + piedi (23 punti), dita (21 per mano) e viso (68 punti) dalle reti addestrate da noi. Dopo il cambio rifai la posa neutra."
                                : "Corpo, viso e mani da Apple Vision.")
                             : "Le nostre reti non sono nell'app (manca ModelliNostri).")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("1. Posa neutra") {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Mettiti in piedi, dritto, braccia lungo i fianchi, bocca chiusa, guardando la webcam. Con due camere devono vederti entrambe.")
                            .font(.callout).foregroundStyle(.secondary)
                        Button(model.calibrated ? "Rifai la calibrazione" : "Calibra (3 secondi)") {
                            model.startCalibration()
                        }
                        .disabled(model.countdown != nil)
                        if model.calibrated { Label("Calibrato", systemImage: "checkmark.circle.fill").foregroundStyle(.green) }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("2. Invio a Blender") {
                    VStack(alignment: .leading, spacing: 6) {
                        Toggle("Invia i movimenti", isOn: $model.sending)
                        HStack {
                            Text("Porta")
                            TextField("9100", text: $model.portText).frame(width: 70)
                        }
                        Text("In Blender: barra laterale (N) → scheda T-rex → Collega.")
                            .font(.callout).foregroundStyle(.secondary)
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("3. Registra su file (anche senza Blender)") {
                    VStack(alignment: .leading, spacing: 6) {
                        Button {
                            model.toggleRecording()
                        } label: {
                            Label(model.recording ? "Ferma (\(String(format: "%.1f", model.recordSeconds)) s)" : "Registra",
                                  systemImage: model.recording ? "stop.circle.fill" : "record.circle")
                        }
                        .tint(model.recording ? .red : nil)
                        if let u = model.lastSavedJSON, !model.recording {
                            Text("Salvato: \(u.deletingPathExtension().lastPathComponent) (.json e .py)")
                                .font(.callout).foregroundStyle(.secondary)
                            Button("Mostra nel Finder") { model.showInFinder() }
                        }
                        if let e = model.saveError { Text(e).font(.callout).foregroundStyle(.red) }
                        Text("In Blender: Scripting → apri il file .py → Run Script, oppure scheda T-rex → Carica registrazione.")
                            .font(.callout).foregroundStyle(.secondary)
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("4. Regista AI (Apple Intelligence, sul Mac)") {
                    VStack(alignment: .leading, spacing: 6) {
                        if model.directorAvailable {
                            Text("Descrivi una mossa: l'AI la crea e il T-rex la esegue in Blender.")
                                .font(.callout).foregroundStyle(.secondary)
                            TextField("es. il T-rex ruggisce e si guarda intorno", text: $model.directorText, axis: .vertical)
                                .lineLimit(2...4)
                            HStack {
                                Button {
                                    Task { await model.createMove() }
                                } label: {
                                    Label("Crea la mossa", systemImage: "sparkles")
                                }
                                .disabled(model.directorBusy || model.playing)
                                if model.directorBusy { ProgressView().controlSize(.small); Text("Ci penso…").font(.callout) }
                                if model.playing { Text("In riproduzione…").font(.callout).foregroundStyle(.green) }
                            }
                            if let r = model.directorResult {
                                Text(r).font(.callout)
                                HStack {
                                    Button("Riproduci di nuovo") { model.replayMove() }.disabled(model.playing)
                                    Button("Mostra nel Finder") { model.showInFinder() }
                                }
                            }
                            if let e = model.directorError { Text(e).font(.callout).foregroundStyle(.red) }
                        } else {
                            Text(model.directorUnavailableReason).font(.callout).foregroundStyle(.orange)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("Valori") {
                    VStack(spacing: 4) {
                        ForEach(Channels.all, id: \.self) { k in
                            ValueRow(label: Self.labels[k] ?? k, value: model.values[k], isJaw: Channels.isUnit(k),
                                     isSway: k == "sway")
                        }
                    }
                }
            }
            .padding()
        }
    }
}

struct ValueRow: View {
    let label: String
    let value: Float?
    let isJaw: Bool
    let isSway: Bool

    var body: some View {
        HStack(spacing: 8) {
            Text(label).font(.caption).frame(width: 115, alignment: .leading)
            GeometryReader { g in
                let v = CGFloat(value ?? 0)
                let frac: CGFloat = isJaw ? v : (isSway ? v * 4 : v / 90)
                let w = min(1, abs(frac)) * (isJaw ? g.size.width : g.size.width / 2)
                ZStack(alignment: .leading) {
                    RoundedRectangle(cornerRadius: 3).fill(Color.secondary.opacity(0.15))
                    RoundedRectangle(cornerRadius: 3).fill(Color.accentColor)
                        .frame(width: w)
                        .offset(x: isJaw ? 0 : (frac >= 0 ? g.size.width / 2 : g.size.width / 2 - w))
                }
            }
            .frame(height: 8)
            Text(value.map { isJaw ? String(format: "%.0f%%", $0 * 100)
                                   : (isSway ? String(format: "%+.2f", $0) : String(format: "%+.0f°", $0)) } ?? "–")
                .font(.caption.monospacedDigit()).frame(width: 48, alignment: .trailing)
        }
    }
}
