
struct IdentityProbe: View {
    @State private var generation = 0
    var body: some View {
        VStack {
            LocalCounter().id(generation)
            Button("Replace") { generation += 1 }.accessibilityIdentifier("replace")
            Text("Generation \(generation)")
        }
    }
}

struct ReceiptProbe: View {
    @State private var number = 104
    var body: some View {
        VStack {
            Text("Order #\(number) · 50% paid")
            Button("Next") { number += 1 }.accessibilityIdentifier("next")
        }
    }
}

struct SheetProbe: View {
    @State private var open = false
    @State private var result = "Waiting"
    var body: some View {
        VStack {
            Text(result)
            Button("Show") { open = true }.accessibilityIdentifier("show")
        }.sheet(isPresented: $open, onDismiss: { result = "Dismissed" }) {
            Button("Done") { open = false }.accessibilityIdentifier("done")
        }
    }
}

struct LifecycleProbe: View {
    @State private var visible = true
    @State private var departures = 0
    var body: some View {
        VStack {
            if visible {
                Text("Mounted").onDisappear { departures += 1 }
            }
            Text("Departures \(departures)")
            Button("Remove") { visible = false }.accessibilityIdentifier("remove")
        }
    }
}

struct StorageProbe: View {
    @AppStorage("pickupEnabled") private var enabled = false
    @State private var transient = false
    var body: some View {
        VStack {
            Text(enabled ? "Pickup enabled" : "Pickup disabled")
            Text(transient ? "Edited" : "Fresh")
            Button("Save") { enabled = true; transient = true }.accessibilityIdentifier("save")
        }
    }
}
