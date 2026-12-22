import Foundation
import SwiftUI

@main
struct CountertopApp: App {
    private let arguments = ProcessInfo.processInfo.arguments

    var body: some Scene {
        WindowGroup {
            if arguments.contains("-timer-probe") {
                TimerProbe(inStack: arguments.contains("-in-stack"),
                           direct: arguments.contains("-direct"))
            } else if arguments.contains("-conditional-probe") {
                ConditionalProbe()
            } else {
                ContentView()
            }
        }
    }
}
