import Foundation

/// Un fotogramma registrato: tempo dall'inizio, se il corpo era visto, valori dei canali.
struct RecordedFrame {
    let t: Double
    let ok: Bool
    let v: [String: Float]
}

/// Salva una registrazione come due file nella cartella Registrazioni:
///  - .json  i dati (comodi anche come dataset per l'intelligenza artificiale)
///  - .py    uno script da eseguire in Blender che crea l'animazione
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
            "unita": "gradi; jaw 0..1; sway in larghezze dell'immagine",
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
        # Registrazione T-rex Mocap: \(name)
        # Uso: in Blender apri il file del T-rex, vai nella scheda Scripting,
        # apri questo file e premi Run Script (serve l'add-on T-rex Mocap attivo).
        # L'animazione parte dal fotogramma attuale della timeline.
        import bpy

        DATI = r\"\"\"\(text)\"\"\"

        if not hasattr(bpy.ops, "trex_mocap") or not hasattr(bpy.ops.trex_mocap, "carica"):
            raise RuntimeError("Attiva prima l'add-on T-rex Mocap (Edit > Preferences > Add-ons)")
        bpy.ops.trex_mocap.carica(testo=DATI)

        """
        try py.write(to: folder.appendingPathComponent(name + ".py"), atomically: true, encoding: .utf8)
        return json
    }
}
