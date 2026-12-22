import Foundation
import SwiftUI

/// The date is fixed at view creation. SwiftUI supplies the passage of time.
struct TimerProbe: View {
    let inStack: Bool
    let direct: Bool
    @State private var start = Date()

    var body: some View {
        if direct {
            VStack { Text(start, style: .timer).accessibilityIdentifier("elapsed") }
        } else if inStack {
            VStack { elapsed }
        } else {
            elapsed
        }
    }

    private var elapsed: some View {
        Text("\(start, style: .timer) ago")
            .accessibilityIdentifier("elapsed")
    }
}

struct ConditionalProbe: View {
    @State private var showingCounter = true

    var body: some View {
        VStack(spacing: 30) {
            if showingCounter {
                LocalCounter()
            } else {
                Text("Counter removed")
            }
            Button("Toggle counter") { showingCounter.toggle() }
                .accessibilityIdentifier("toggle")
        }
    }
}

private struct LocalCounter: View {
    @State private var count = 0

    var body: some View {
        VStack(spacing: 20) {
            Text("Count: \(count)")
            Button("Increment") { count += 1 }
                .accessibilityIdentifier("increment")
        }
    }
}
