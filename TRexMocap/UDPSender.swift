import Foundation
import Network

/// Sends the values to Blender on the same Mac (127.0.0.1), without going through the internet.
final class UDPSender {
    private var connection: NWConnection?
    private let queue = DispatchQueue(label: "trexmocap.udp")
    private(set) var port: UInt16 = 0

    func open(port: UInt16) {
        close()
        self.port = port
        guard let p = NWEndpoint.Port(rawValue: port) else { return }
        let c = NWConnection(host: "127.0.0.1", port: p, using: .udp)
        c.start(queue: queue)
        connection = c
    }

    func close() {
        connection?.cancel()
        connection = nil
    }

    func send(values: [String: Float], tracking: Bool) {
        guard let c = connection else { return }
        var v: [String: Double] = [:]
        for (k, x) in values { v[k] = (Double(x) * 1000).rounded() / 1000 }
        let packet: [String: Any] = ["ok": tracking, "t": Date().timeIntervalSince1970, "v": v]
        guard let data = try? JSONSerialization.data(withJSONObject: packet) else { return }
        c.send(content: data, completion: .contentProcessed { _ in })
    }
}
