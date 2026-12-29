import Foundation
import OSLog
import SwiftUI
import UIKit

@main
struct CreateGestureApp: App {
    @State private var presenting = false
    @State private var saved = 0
    private let navigationGesture = ProcessInfo.processInfo.arguments.contains("-navigation-gesture")

    var body: some Scene {
        WindowGroup {
            VStack {
                Button("Add Habit") { presenting = true }
                Text(String(saved)).accessibilityIdentifier("saved-count")
            }
            .sheet(isPresented: $presenting) {
                CreateGestureForm(navigationGesture: navigationGesture) { saved += 1 }
            }
        }
    }
}

private struct CreateGestureForm: View {
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    let navigationGesture: Bool
    let save: () -> Void
    private let trace = Logger(subsystem: "org.simparity.tap-diagnostic", category: "create")

    private var scope: String { navigationGesture ? "navigation" : "content" }

    var body: some View {
        if navigationGesture {
            navigation.gesture(keyboardDismissal)
        } else {
            navigation
        }
    }

    private var navigation: some View {
        NavigationStack {
            Group {
                if navigationGesture {
                    fields
                } else {
                    fields.gesture(keyboardDismissal)
                }
            }
            .navigationBarTitle("Add Habit")
            .navigationBarTitleDisplayMode(.inline)
            .navigationBarItems(trailing: Button("Create") {
                trace.notice("create.action scope=\(scope, privacy: .public)")
                save()
                dismiss()
            }.disabled(title.isEmpty))
        }
    }

    private var fields: some View {
        VStack {
            TextField("What do you want to get better at?", text: $title)
                .padding()
            Text("Creativity, inspiration, ideas")
                .padding(.top, 120)
            Spacer()
        }
    }

    private var keyboardDismissal: some Gesture {
        TapGesture().onEnded {
            trace.notice("create.dismiss scope=\(scope, privacy: .public)")
            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        }
    }
}
