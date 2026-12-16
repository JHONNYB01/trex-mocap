import Foundation
import FoundationModels

// Regista AI: un modello linguistico (Apple Intelligence, gira sul Mac) trasforma
// una frase in italiano in una sequenza di pose chiave del T-rex. Le pose usano
// gli stessi canali del mocap, quindi Blender le tratta come una registrazione vera.

@Generable(description: "Una posa del T-rex in un certo istante. Gli angoli sono in gradi, 0 = posa di riposo.")
struct PosaChiave {
    @Guide(description: "Istante della posa in secondi dall'inizio")
    var tempo: Double
    @Guide(description: "Bocca: 0 chiusa, 1 spalancata (ruggito)", .range(0...1))
    var bocca: Double
    @Guide(description: "Testa che gira: + verso la sinistra del T-rex, - verso la destra", .range(-60...60))
    var testaGira: Double
    @Guide(description: "Testa su/giù: + abbassa la testa, - alza la testa verso il cielo", .range(-40...40))
    var testaSu: Double
    @Guide(description: "Testa inclinata di lato: + verso sinistra", .range(-30...30))
    var testaInclina: Double
    @Guide(description: "Busto: + si piega in avanti (verso terra), - si raddrizza all'indietro", .range(-30...45))
    var bustoAvanti: Double
    @Guide(description: "Tutto il corpo ruota: + verso sinistra", .range(-90...90))
    var corpoGira: Double
    @Guide(description: "Coscia sinistra: + gamba in avanti (passo), - indietro", .range(-40...60))
    var gambaSinistra: Double
    @Guide(description: "Ginocchio sinistro piegato: 0 dritto, 90 molto piegato", .range(0...90))
    var ginocchioSinistro: Double
    @Guide(description: "Coscia destra: + gamba in avanti (passo), - indietro", .range(-40...60))
    var gambaDestra: Double
    @Guide(description: "Ginocchio destro piegato: 0 dritto, 90 molto piegato", .range(0...90))
    var ginocchioDestro: Double
    @Guide(description: "Braccine in avanti: + avanti, - indietro", .range(-60...60))
    var braccia: Double
    @Guide(description: "Artigli delle mani: 0 aperti, 1 chiusi", .range(0...1))
    var artigli: Double
}

@Generable(description: "Una mossa animata del T-rex")
struct Mossa {
    @Guide(description: "Nome breve della mossa, in italiano, senza spazi (es. ruggito_feroce)")
    var nome: String
    @Guide(description: "Spiegazione in una o due frasi di cosa fa il T-rex e perché")
    var spiegazione: String
    @Guide(description: "Durata totale in secondi", .range(1...12))
    var durata: Double
    @Guide(description: "Pose chiave in ordine di tempo: la prima a 0, l'ultima alla durata. Da 4 a 14 pose.",
           .count(4...14))
    var pose: [PosaChiave]
}

enum Director {
    static let instructions = """
    Sei il regista di animazione di un Tyrannosaurus rex in 3D. Ricevi una richiesta \
    in italiano e crei una mossa come sequenza di pose chiave nel tempo.
    Regole:
    - La prima posa (tempo 0) e l'ultima tornano vicino al riposo (valori vicini a 0, bocca 0), \
    così le mosse si possono mettere una dopo l'altra.
    - Movimenti credibili per un animale di 7 tonnellate: pesanti, con anticipo prima \
    dei gesti forti (es. prima di ruggire abbassa un po' la testa, poi la alza e spalanca la bocca).
    - Per camminare alterna le gambe: una avanti (+25..+40) con ginocchio piegato, l'altra indietro.
    - Un ruggito dura 1-2 secondi con bocca a 1, testa un po' alzata (testaSu negativo) e busto in avanti.
    - Annusare: testa bassa (testaSu positivo), piccoli movimenti a destra e sinistra, bocca quasi chiusa.
    - Le braccine del T-rex sono piccole: muovile poco.
    - Distanzia le pose di 0.3-1.5 secondi.
    """

    static var available: Bool {
        if case .available = SystemLanguageModel.default.availability { return true }
        return false
    }

    static var unavailableReason: String {
        switch SystemLanguageModel.default.availability {
        case .available: return ""
        case .unavailable(.appleIntelligenceNotEnabled):
            return "Attiva Apple Intelligence in Impostazioni di Sistema."
        case .unavailable(.modelNotReady):
            return "Il modello si sta ancora scaricando: riprova più tardi."
        case .unavailable(.deviceNotEligible):
            return "Questo Mac non supporta Apple Intelligence."
        default:
            return "Il modello AI non è disponibile."
        }
    }

    /// Chiede al modello una mossa per la frase data.
    static func create(_ request: String) async throws -> Mossa {
        let session = LanguageModelSession(instructions: instructions)
        let r = try await session.respond(to: "Richiesta: \(request)", generating: Mossa.self,
                                          options: GenerationOptions(temperature: 0.7))
        return r.content
    }

    static func values(_ p: PosaChiave) -> [String: Double] {
        [
            "jaw": p.bocca, "headYaw": p.testaGira, "headPitch": p.testaSu, "headRoll": p.testaInclina,
            "torsoPitch": p.bustoAvanti, "bodyYaw": p.corpoGira,
            "hipFlexL": p.gambaSinistra, "kneeL": p.ginocchioSinistro,
            "hipFlexR": p.gambaDestra, "kneeR": p.ginocchioDestro,
            "shFlexL": p.braccia, "shFlexR": p.braccia,
            "dita1L": p.artigli, "dita2L": p.artigli, "dita1R": p.artigli, "dita2R": p.artigli,
        ]
    }

    /// Dalle pose chiave ai fotogrammi (30 al secondo), con passaggi morbidi.
    /// Il modello a volte sbaglia i tempi: le pose vengono distribuite sulla durata
    /// e la mossa parte e finisce sempre dalla posa di riposo.
    static func frames(from m: Mossa, fps: Double = 30) -> [RecordedFrame] {
        let sorted = m.pose.sorted { $0.tempo < $1.tempo }
        guard let first = sorted.first, let last = sorted.last else { return [] }
        let durata = max(m.durata, 1)
        let t0 = first.tempo, t1 = max(last.tempo, t0 + 0.001)
        let lead = 0.5, tail = 0.8
        let rest = Dictionary(uniqueKeysWithValues: values(first).keys.map { ($0, 0.0) })
        var keys: [(t: Double, v: [String: Double])] = [(0, rest)]
        for p in sorted {
            let t = lead + (p.tempo - t0) / (t1 - t0) * durata
            if t > keys.last!.t + 0.05 { keys.append((t, values(p))) }
        }
        keys.append((keys.last!.t + tail, rest))

        var out: [RecordedFrame] = []
        let end = keys.last!.t
        var j = 0
        for i in 0...Int(end * fps) {
            let t = Double(i) / fps
            while j + 1 < keys.count - 1 && keys[j + 1].t <= t { j += 1 }
            let a = keys[j], b = keys[min(j + 1, keys.count - 1)]
            var k = max(0, min(1, (t - a.t) / max(b.t - a.t, 1e-6)))
            k = k * k * (3 - 2 * k)   // accelera e frena come un movimento vero
            var v: [String: Float] = [:]
            for (name, x) in a.v { v[name] = Float(x + (b.v[name, default: x] - x) * k) }
            out.append(RecordedFrame(t: t, ok: true, v: v))
        }
        return out
    }
}
