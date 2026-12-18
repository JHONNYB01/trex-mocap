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

// MARK: - the T-rex bones projected onto your body

struct SkeletonOverlay: View {
    let points: [String: CGPoint]
    let ok: Bool
    var labels = true

    /// each segment of your body -> the T-rex bone it moves (name, colour)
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
        ("leftHip", "rightHip", "Bacino → tail", .purple),
        ("leftHip", "leftKnee", "Coscia.L", .blue),
        ("leftKnee", "leftAnkle", "Stinco + foot.L", .blue),
        ("rightHip", "rightKnee", "Coscia.R", .pink),
        ("rightKnee", "rightAnkle", "Stinco + foot.R", .pink),
    ]

    var body: some View {
        Canvas { ctx, size in
            // the video is mirrored: so are the points, but the labels stay readable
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

            // mouth -> jaw
            let lips = (0..<40).compactMap { p("bocca.\($0)") }
            if lips.count > 2 {
                var path = Path(); path.addLines(lips); path.closeSubpath()
                ctx.stroke(path, with: .color(.red), lineWidth: 2)
                if let right = lips.max(by: { $0.x < $1.x }) { label("Mascella", at: right, .red) }
            }

            // hands -> T-rex fingers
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

            // feet (our network): ankle -> heel, big toe, little toe
            for (side, pre) in [("L", "left"), ("R", "right")] {
                guard let a = p(pre + "Ankle") else { continue }
                for n in ["tallone", "alluce", "mignoloPiede"] {
                    if let q = p(n + side) { line(a, q, .orange, 3) }
                }
                if let q = p("alluce" + side) { label("Toes.\(side)", at: q, .orange) }
            }
            // face (our network): 68 points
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

// MARK: - main window

struct ContentView: View {
    @EnvironmentObject var model: AppModel

    static let labels: [String: String] = [
        "jaw": "Mouth", "headYaw": "Head: turn", "headPitch": "Head: up/down",
        "headRoll": "Head: tilt", "torsoPitch": "Torso: forward",
        "torsoSide": "Torso: sideways", "torsoTwist": "Torso: twist",
        "bodyYaw": "Body: turn", "sway": "Hips: shift",
        "hipFlexL": "Left leg: forward", "hipAbdL": "Left leg: out", "kneeL": "Left knee",
        "hipFlexR": "Right leg: forward", "hipAbdR": "Right leg: out", "kneeR": "Right knee",
        "shFlexL": "Left arm: forward", "shAbdL": "Left arm: out", "elbowL": "Left elbow",
        "shFlexR": "Right arm: forward", "shAbdR": "Right arm: out", "elbowR": "Right elbow",
        "dita1L": "Left hand: index", "dita2L": "Left hand: other fingers",
        "dita1R": "Right hand: index", "dita2R": "Right hand: other fingers",
        "piedeL": "Left foot", "piedeR": "Right foot",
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
                Text("Camera access is not allowed.\nSystem Settings → Privacy & Security → Camera → turn on T-rex Mocap.")
                    .multilineTextAlignment(.center).foregroundStyle(.white).padding()
            } else {
                ZStack {
                    if let f = model.frame {
                        Image(decorative: f, scale: 1).resizable()
                            .scaleEffect(x: -1, y: 1)   // mirrored, like looking in a mirror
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
                            Text("Side view").font(.caption.bold()).foregroundStyle(.white)
                                .padding(4).background(.black.opacity(0.6))
                        }
                        .border(model.fusionActive ? Color.green : Color.orange, width: 2)
                        .padding(12)
                    }
                }
                if let c = model.countdown {
                    Text(c == 0 ? "Hold still!" : "\(c)")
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

                Picker("Side camera", selection: $model.sideCameraID) {
                    Text("None").tag("")
                    ForEach(model.cameras.filter { $0.uniqueID != model.selectedCameraID }, id: \.uniqueID) {
                        Text($0.localizedName).tag($0.uniqueID)
                    }
                }
                HStack(alignment: .top) {
                    if model.sideCameraID.isEmpty {
                        Text("For more precision: put an iPhone to your side (at 90°, 2–3 m away). With Continuity Camera it shows up here as a webcam.")
                            .font(.callout).foregroundStyle(.secondary)
                    } else {
                        Circle().fill(model.fusionActive ? .green : .orange).frame(width: 10, height: 10).padding(.top, 5)
                        Text(model.fusionActive ? "Two cameras combined: more precise depth"
                             : (!model.sideTracking ? "The side camera can't see all of you"
                                : (model.sideAligned ? "Aligned, waiting…" : "Press Calibrate to align the two cameras")))
                            .font(.callout)
                        Spacer()
                        Text("\(Int(model.sideFps)) fps").foregroundStyle(.secondary).monospacedDigit()
                    }
                }
                Button("Refresh camera list") { model.refreshCameras() }.controlSize(.small)

                HStack {
                    Circle().fill(model.tracking ? .green : .orange).frame(width: 10, height: 10)
                    Text(model.tracking ? "I can see you" : "I can't see all of you: step back")
                    Spacer()
                    Text("\(Int(model.fps)) fps").foregroundStyle(.secondary).monospacedDigit()
                }
                Toggle("Show T-rex bone names", isOn: $model.showLabels)

                GroupBox("Engine") {
                    VStack(alignment: .leading, spacing: 6) {
                        Picker("Body tracker", selection: $model.usaNostra) {
                            Text("Our network").tag(true)
                            Text("Apple Vision").tag(false)
                        }
                        .pickerStyle(.segmented)
                        .disabled(!model.nostraDisponibile)
                        Text(model.nostraDisponibile
                             ? (model.usaNostra
                                ? "Body + feet (23 points), fingers (21 per hand) and face (68 points) from our own trained networks. After switching, redo the neutral pose."
                                : "Body, face and hands from Apple Vision.")
                             : "Our networks are not in the app (ModelliNostri is missing).")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("1. Neutral pose") {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Stand up straight, arms by your sides, mouth closed, looking at the webcam. With two cameras, both must see you.")
                            .font(.callout).foregroundStyle(.secondary)
                        Button(model.calibrated ? "Calibrate again" : "Calibrate (3 seconds)") {
                            model.startCalibration()
                        }
                        .disabled(model.countdown != nil)
                        if model.calibrated { Label("Calibrated", systemImage: "checkmark.circle.fill").foregroundStyle(.green) }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("2. Send to Blender") {
                    VStack(alignment: .leading, spacing: 6) {
                        Toggle("Send movements", isOn: $model.sending)
                        HStack {
                            Text("Port")
                            TextField("9100", text: $model.portText).frame(width: 70)
                        }
                        Text("In Blender: sidebar (N) → T-rex tab → Connect.")
                            .font(.callout).foregroundStyle(.secondary)
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("3. Record to file (works without Blender)") {
                    VStack(alignment: .leading, spacing: 6) {
                        Button {
                            model.toggleRecording()
                        } label: {
                            Label(model.recording ? "Stop (\(String(format: "%.1f", model.recordSeconds)) s)" : "Record",
                                  systemImage: model.recording ? "stop.circle.fill" : "record.circle")
                        }
                        .tint(model.recording ? .red : nil)
                        if let u = model.lastSavedJSON, !model.recording {
                            Text("Saved: \(u.deletingPathExtension().lastPathComponent) (.json and .py)")
                                .font(.callout).foregroundStyle(.secondary)
                            Button("Show in Finder") { model.showInFinder() }
                        }
                        if let e = model.saveError { Text(e).font(.callout).foregroundStyle(.red) }
                        Text("In Blender: Scripting → open the .py file → Run Script, or T-rex tab → Load recording.")
                            .font(.callout).foregroundStyle(.secondary)
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("4. AI Director (Apple Intelligence, on the Mac)") {
                    VStack(alignment: .leading, spacing: 6) {
                        if model.directorAvailable {
                            Text("Describe a move: the AI creates it and the T-rex performs it in Blender.")
                                .font(.callout).foregroundStyle(.secondary)
                            TextField("e.g. the T-rex roars and looks around", text: $model.directorText, axis: .vertical)
                                .lineLimit(2...4)
                            HStack {
                                Button {
                                    Task { await model.createMove() }
                                } label: {
                                    Label("Create the move", systemImage: "sparkles")
                                }
                                .disabled(model.directorBusy || model.playing)
                                if model.directorBusy { ProgressView().controlSize(.small); Text("Thinking…").font(.callout) }
                                if model.playing { Text("Playing…").font(.callout).foregroundStyle(.green) }
                            }
                            if let r = model.directorResult {
                                Text(r).font(.callout)
                                HStack {
                                    Button("Play again") { model.replayMove() }.disabled(model.playing)
                                    Button("Show in Finder") { model.showInFinder() }
                                }
                            }
                            if let e = model.directorError { Text(e).font(.callout).foregroundStyle(.red) }
                        } else {
                            Text(model.directorUnavailableReason).font(.callout).foregroundStyle(.orange)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }

                GroupBox("Values") {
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
