import SwiftUI

struct ContentView: View {
    @State private var checkout = Checkout()
    private let ink = Color(red: 0.12, green: 0.16, blue: 0.16)
    private let paper = Color(red: 0.97, green: 0.96, blue: 0.93)
    private let orange = Color(red: 0.78, green: 0.27, blue: 0.10)
    private let teal = Color(red: 0.02, green: 0.38, blue: 0.31)

    private var title: String {
        switch checkout.phase {
        case .ready: return "Your order"
        case .uncertain: return "No reply yet"
        case .confirmed: return "Order confirmed"
        }
    }

    private var message: String {
        switch checkout.phase {
        case .ready: return "Pick up at the front counter."
        case .uncertain: return "Retry to check the original order."
        case .confirmed: return "Show this number at the counter."
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Countertop").font(.system(size: 23, weight: .bold, design: .serif))
                Spacer()
                Text("PICKUP").font(.system(size: 12, weight: .bold)).foregroundColor(teal)
            }
            .padding(.bottom, 18)
            Divider()
            Spacer()
            Text(title)
                .font(.system(size: 34, weight: .bold, design: .serif))
                .accessibilityIdentifier("status")
            Text(message).font(.system(size: 16)).padding(.top, 10)
            VStack(alignment: .leading, spacing: 16) {
                HStack {
                    Text("Maple latte").font(.system(size: 20, weight: .semibold))
                    Spacer()
                    Text("$5.50").font(.system(size: 18, weight: .medium))
                }
                Text("12 oz  /  Oat milk").font(.system(size: 15)).foregroundColor(teal)
                Divider()
                HStack {
                    Text("Total").font(.headline)
                    Spacer()
                    Text("$5.50").font(.headline)
                }
            }
            .padding(22)
            .background(Color.white)
            .cornerRadius(18)
            .padding(.top, 30)
            Spacer()
            if let number = checkout.receipt {
                Text("Pickup #\(number)")
                    .font(.system(size: 28, weight: .bold, design: .rounded))
                    .foregroundColor(.white)
                    .frame(maxWidth: .infinity, minHeight: 60)
                    .background(teal)
                    .cornerRadius(14)
                    .accessibilityIdentifier("receipt")
            } else {
                Button(action: { checkout.submit() }) {
                    Text(checkout.phase == .ready ? "Place order" : "Retry")
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundColor(.white)
                        .frame(maxWidth: .infinity, minHeight: 60)
                        .background(checkout.phase == .ready ? ink : orange)
                        .cornerRadius(14)
                }
                .accessibilityIdentifier("submit")
            }
            HStack {
                Text("Attempts: \(checkout.attempts)").accessibilityIdentifier("attempts")
                Spacer()
                Text("Orders: \(checkout.orderCount)").accessibilityIdentifier("orders")
            }
            .font(.system(size: 14, weight: .medium, design: .monospaced))
            .padding(.top, 22)
        }
        .foregroundColor(ink)
        .padding(.horizontal, 24)
        .padding(.vertical, 25)
        .background(paper.ignoresSafeArea())
    }
}
