
private struct CounterRow: View {
    let name: String
    @State private var quantity = 0
    var body: some View {
        VStack {
            Text("\(name): \(quantity)")
            Button("Add \(name)") { quantity += 1 }.accessibilityIdentifier("add" + name)
        }
    }
}

private struct EditQuantity: View {
    @Binding var count: Int
    var body: some View {
        Button("Increase") { count += 1 }.accessibilityIdentifier("increase")
    }
}

struct BasketProbe: View {
    @State private var names = ["Apples", "Pears"]
    @State private var count = 1
    var body: some View {
        VStack(spacing: 20) {
            ForEach(names, id: \.self) { name in CounterRow(name: name) }
            Text("First: \(names[0])")
            Text("Guests: \(count)")
            EditQuantity(count: $count)
            Button("Reverse") { names.reverse() }.accessibilityIdentifier("reverse")
            Button("Insert") { names.insert("Limes", at: 0) }.accessibilityIdentifier("insert")
        }
    }
}

struct TicketProbe: View {
    @State private var paid = false
    @State private var created = Date()
    var body: some View {
        VStack(spacing: 20) {
            HStack(spacing: 20) {
                Text("Tea").accessibilityIdentifier("item")
                Text("Total").accessibilityIdentifier("total")
            }
            Text(paid ? "Café ☕️" : "Not paid").accessibilityIdentifier("status")
            Text("ETA \(created, style: .timer) · 2 guests").accessibilityIdentifier("eta")
            Button("Pay") { paid = true }.accessibilityIdentifier("pay")
                .accessibilityLabel("Complete purchase")
        }
    }
}

struct DetailsProbe: View {
    @State private var path: [Int] = []
    @State private var note = "None"
    @State private var cover = false
    @State private var alert = false
    var body: some View {
        NavigationStack(path: $path) {
            VStack(spacing: 20) {
                Text("Home \(note)")
                Button("Details") { path.append(104) }.accessibilityIdentifier("details")
                Button("Cover") { cover = true }.accessibilityIdentifier("cover")
                Button("Discard") { alert = true }.accessibilityIdentifier("discard")
            }
            .navigationDestination(for: Int.self) { value in
                VStack {
                    Text("Receipt \(value)")
                    Button("Return") { note = "Visited"; path.removeLast() }
                        .accessibilityIdentifier("return")
                }
            }
            .fullScreenCover(isPresented: $cover) {
                Button("Accept") { note = "Accepted"; cover = false }
                    .accessibilityIdentifier("accept")
            }
            .alert("Discard changes?", isPresented: $alert) {
                Button("Keep editing", role: .cancel) { note = "Kept" }
            }
        }
    }
}

private struct WorkItem: View {
    let version: Int
    @Binding var appearances: Int
    @Binding var finished: Int
    var body: some View {
        Text("Worker \(version)")
            .onAppear { appearances += 1 }
            .task(id: version) {
                await Task.yield()
                if !Task.isCancelled { finished = version }
            }
    }
}

struct WorkProbe: View {
    @State private var version = 1
    @State private var mounted = true
    @State private var appearances = 0
    @State private var finished = 0
    @State private var changes = 0
    var body: some View {
        VStack(spacing: 20) {
            if mounted {
                WorkItem(version: version, appearances: $appearances, finished: $finished)
            } else { Text("Stopped") }
            Text("Appeared \(appearances)")
            Text("Finished \(finished)")
            Text("Changes \(changes)")
            Button("Reload") { version += 1 }.accessibilityIdentifier("reload")
            Button("Mount") { mounted.toggle() }.accessibilityIdentifier("mount")
        }.onChange(of: version) { _, _ in changes += 1 }
    }
}

struct PreferencesProbe: View {
    @AppStorage("quantity") private var quantity = 0
    @AppStorage("nickname") private var nickname = "Guest"
    @AppStorage("lastOrder") private var lastOrder = "None"
    @AppStorage("seat") private var seat = 10
    @AppStorage("guests") private var guests = 0
    @State private var edited = false
    var body: some View {
        VStack(spacing: 15) {
            Text(edited ? "Edited" : "Fresh")
            Text("Quantity \(quantity)")
            Text("Name \(nickname)")
            Text("Last \(lastOrder)")
            Text("Seat \(seat)")
            Text("Guests \(guests)")
            Button("Two") { quantity = 2; edited = true }.accessibilityIdentifier("two")
            Button("Three") { quantity = 3; edited = true }.accessibilityIdentifier("three")
            Button("Name") { nickname = "Zoë 🍐"; edited = true }.accessibilityIdentifier("name")
            Button("Save order") { lastOrder = "104"; edited = true }.accessibilityIdentifier("saveOrder")
            Button("Clear") {
                UserDefaults.standard.removeObject(forKey: "lastOrder")
                edited = true
            }.accessibilityIdentifier("clear")
            Button("Add guests") { guests = 2; edited = true }.accessibilityIdentifier("addGuests")
            Button("Move") { seat = 12; edited = true }.accessibilityIdentifier("move")
        }
    }
}
