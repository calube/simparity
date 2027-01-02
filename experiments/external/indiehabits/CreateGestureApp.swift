import Foundation
import OSLog
import SwiftUI
import UIKit

private enum GestureScope: String {
    case content
    case navigation
    case simultaneous
}

@main
struct CreateGestureApp: App {
    var body: some Scene {
        WindowGroup { CreateGestureRoot() }
    }
}

private struct CreateGestureRoot: View {
    @State private var presenting = false
    @State private var saved = 0
    private let trace = Logger(subsystem: "org.simparity.tap-diagnostic", category: "create")
    private var gestureScope: GestureScope {
        let arguments = ProcessInfo.processInfo.arguments
        if arguments.contains("-simultaneous-navigation-gesture") { return .simultaneous }
        return arguments.contains("-navigation-gesture") ? .navigation : .content
    }

    var body: some View {
        VStack {
            Button("Add Habit") {
                presenting = true
                trace.notice("create.add")
            }
            Text(String(saved)).accessibilityIdentifier("saved-count")
        }
        .sheet(isPresented: $presenting) {
            CreateGestureForm(scope: gestureScope) { saved += 1 }
        }
    }
}

private struct CreateGestureForm: View {
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    let scope: GestureScope
    let save: () -> Void
    private let trace = Logger(subsystem: "org.simparity.tap-diagnostic", category: "create")

    var body: some View {
        switch scope {
        case .content:
            navigation
        case .navigation:
            navigation.gesture(keyboardDismissal)
        case .simultaneous:
            navigation.simultaneousGesture(keyboardDismissal)
        }
    }

    private var navigation: some View {
        NavigationStack {
            Group {
                if scope == .content {
                    fields.gesture(keyboardDismissal)
                } else {
                    fields
                }
            }
            .navigationBarTitle("Add Habit")
            .navigationBarTitleDisplayMode(.inline)
            .navigationBarItems(trailing: Button("Create") {
                trace.notice("create.action scope=\(scope.rawValue, privacy: .public)")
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
            trace.notice("create.dismiss scope=\(scope.rawValue, privacy: .public)")
            UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        }
    }
}
