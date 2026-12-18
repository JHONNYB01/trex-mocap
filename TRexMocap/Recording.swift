import Foundation

/// A recorded frame: time from the start, whether the body was seen, channel values.
struct RecordedFrame {
    let t: Double
    let ok: Bool
    let v: [String: Float]
}

/// Saves a recording as two files in the Registrazioni folder:
///  - .json  the data (also handy as a dataset for AI)
///  - .py    a script to run in Blender that creates the animation
enum RecordingWriter {
    static var folder: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Desktop/TRexMocap/Registrazioni", isDirectory: true)
    }

    static func save(frames: [RecordedFrame], calibrated: Bool, prefix: String = "mossa",
                     extra: [String: Any] = [:]) throws -> URL {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd_HH-mm-ss"
        let name = prefix + "_" + f.string(from: Date())

        let rounded: [[String: Any]] = frames.map { fr in
            var v: [String: Double] = [:]
            for (k, x) in fr.v { v[k] = (Double(x) * 1000).rounded() / 1000 }
            return ["t": (fr.t * 1000).rounded() / 1000, "ok": fr.ok, "v": v]
        }
        var clip: [String: Any] = [
            "formato": "trex-mocap-1",
            "unita": "degrees; jaw 0..1; sway in image widths",
            "calibrato": calibrated,
            "durata": frames.last?.t ?? 0,
            "canali": Channels.all,
            "fotogrammi": rounded,
        ]
        for (k, v) in extra { clip[k] = v }
        let data = try JSONSerialization.data(withJSONObject: clip, options: [.sortedKeys])
        let json = folder.appendingPathComponent(name + ".json")
        try data.write(to: json)

        let text = String(decoding: data, as: UTF8.self)
        let py = """
        # T-rex Mocap recording: \(name)
        # Usage: in Blender open the T-rex file, go to the Scripting tab,
        # open this file and press Run Script (the T-rex Mocap add-on must be enabled).
        # The animation starts from the current frame of the timeline.
        import bpy

        DATI = r\"\"\"\(text)\"\"\"

        if not hasattr(bpy.ops, "trex_mocap") or not hasattr(bpy.ops.trex_mocap, "carica"):
            raise RuntimeError("Enable the T-rex Mocap add-on first (Edit > Preferences > Add-ons)")
        bpy.ops.trex_mocap.carica(testo=DATI)

        """
        try py.write(to: folder.appendingPathComponent(name + ".py"), atomically: true, encoding: .utf8)
        return json
    }
}
