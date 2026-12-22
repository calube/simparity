// A deterministic, in-memory server. Losing a response must not create a second order.
struct Cafe {
    private var receipts: [Int: Int] = [:]
    var orderCount: Int { receipts.count }

    mutating func place(key: Int) -> Int {
        if let receipt = receipts[key] { return receipt }
        let receipt = 104 + receipts.count
        receipts[key] = receipt
        return receipt
    }
}

struct Checkout {
    enum Phase { case ready, uncertain, confirmed }
    private(set) var phase = Phase.ready
    private(set) var attempts = 0
    private(set) var receipt: Int?
    private var cafe = Cafe()
    private let orderKey = 43
    var orderCount: Int { cafe.orderCount }

    mutating func submit() {
        guard phase != .confirmed else { return }
        attempts += 1
        let number = cafe.place(key: orderKey)
        if attempts == 1 {
            // The cafe committed the order. The first response never reached the app.
            phase = .uncertain
            return
        }
        receipt = number
        phase = .confirmed
    }
}
