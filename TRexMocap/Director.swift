import Foundation
import FoundationModels

// AI director: a language model (Apple Intelligence, running on the Mac) turns
// a sentence into a sequence of T-rex key poses. The poses use the same
// channels as the mocap, so Blender treats them like a real recording.

@Generable(description: "A T-rex pose at a given instant. Angles are in degrees, 0 = rest pose.")
struct PosaChiave {
    @Guide(description: "Time of the pose in seconds from the start")
    var tempo: Double
    @Guide(description: "Mouth: 0 closed, 1 wide open (roar)", .range(0...1))
    var bocca: Double
    @Guide(description: "Head turn: + towards the T-rex's left, - towards its right", .range(-60...60))
    var testaGira: Double
    @Guide(description: "Head up/down: + lowers the head, - raises the head towards the sky", .range(-40...40))
    var testaSu: Double
    @Guide(description: "Head tilted sideways: + towards the left", .range(-30...30))
    var testaInclina: Double
    @Guide(description: "Torso: + bends forward (towards the ground), - straightens backwards", .range(-30...45))
    var bustoAvanti: Double
    @Guide(description: "Whole body turns: + towards the left", .range(-90...90))
    var corpoGira: Double
    @Guide(description: "Left thigh: + leg forward (step), - backward", .range(-40...60))
    var gambaSinistra: Double
    @Guide(description: "Left knee bend: 0 straight, 90 very bent", .range(0...90))
    var ginocchioSinistro: Double
    @Guide(description: "Right thigh: + leg forward (step), - backward", .range(-40...60))
    var gambaDestra: Double
    @Guide(description: "Right knee bend: 0 straight, 90 very bent", .range(0...90))
    var ginocchioDestro: Double
    @Guide(description: "Little arms forward: + forward, - backward", .range(-60...60))
    var braccia: Double
    @Guide(description: "Hand claws: 0 open, 1 closed", .range(0...1))
    var artigli: Double
}

@Generable(description: "An animated T-rex move")
struct Mossa {
    @Guide(description: "Short name of the move, in English, without spaces (e.g. fierce_roar)")
    var nome: String
    @Guide(description: "Explanation in one or two sentences of what the T-rex does and why")
    var spiegazione: String
    @Guide(description: "Total duration in seconds", .range(1...12))
    var durata: Double
    @Guide(description: "Key poses in time order: the first at 0, the last at the duration. From 4 to 14 poses.",
           .count(4...14))
    var pose: [PosaChiave]
}

enum Director {
    static let instructions = """
    You are the animation director of a 3D Tyrannosaurus rex. You receive a request \
    and create a move as a sequence of key poses over time.
    Rules:
    - The first pose (tempo 0) and the last one return close to rest (values near 0, bocca 0), \
    so moves can be chained one after another.
    - Believable motion for a 7-tonne animal: heavy, with anticipation before \
    strong gestures (e.g. before roaring it lowers its head a little, then raises it and opens its mouth wide).
    - To walk, alternate the legs: one forward (+25..+40) with the knee bent, the other backward.
    - A roar lasts 1-2 seconds with bocca at 1, head slightly raised (negative testaSu) and torso forward.
    - Sniffing: head low (positive testaSu), small movements left and right, mouth almost closed.
    - The T-rex's little arms are small: move them only a little.
    - Space the poses 0.3-1.5 seconds apart.
    """

    static var available: Bool {
        if case .available = SystemLanguageModel.default.availability { return true }
        return false
    }

    static var unavailableReason: String {
        switch SystemLanguageModel.default.availability {
        case .available: return ""
        case .unavailable(.appleIntelligenceNotEnabled):
            return "Turn on Apple Intelligence in System Settings."
        case .unavailable(.modelNotReady):
            return "The model is still downloading: try again later."
        case .unavailable(.deviceNotEligible):
            return "This Mac doesn't support Apple Intelligence."
        default:
            return "The AI model is not available."
        }
    }

    /// Asks the model for a move for the given sentence.
    static func create(_ request: String) async throws -> Mossa {
        let session = LanguageModelSession(instructions: instructions)
        let r = try await session.respond(to: "Request: \(request)", generating: Mossa.self,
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

    /// From key poses to frames (30 per second), with smooth transitions.
    /// The model sometimes gets the timing wrong: the poses are spread over the duration
    /// and the move always starts and ends at the rest pose.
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
            k = k * k * (3 - 2 * k)   // speeds up and slows down like a real movement
            var v: [String: Float] = [:]
            for (name, x) in a.v { v[name] = Float(x + (b.v[name, default: x] - x) * k) }
            out.append(RecordedFrame(t: t, ok: true, v: v))
        }
        return out
    }
}
