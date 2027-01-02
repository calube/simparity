import CoreGraphics
import Foundation
import XCTest

/// Run from a separate test host after installing the unchanged app.
final class ViewLifecycleUITests: XCTestCase {
    @MainActor
    func testConditionalContent() throws {
        let (app, toggle) = try openIfElse()
        Thread.sleep(forTimeInterval: 0.5)
        let before = try conditionalState(app, toggle)
        let switchFrame = toggle.frame
        let appFrame = app.frame
        guard !switchFrame.isEmpty, !appFrame.isEmpty, appFrame.contains(switchFrame) else {
            throw ObservationError.switchUnavailable
        }
        // The accessibility frame spans the row. On the pinned profile the on-state
        // thumb sits at the trailing end of the switch, exposing the leading track.
        let actuator = CGPoint(x: switchFrame.maxX - switchFrame.height * 1.25, y: switchFrame.midY)
        guard switchFrame.contains(actuator) else {
            throw ObservationError.switchUnavailable
        }
        let offset = CGVector(dx: (actuator.x - appFrame.minX) / appFrame.width,
                              dy: (actuator.y - appFrame.minY) / appFrame.height)
        let target = XCTAttachment(string: "Switch frame: \(switchFrame), tap offset: \(offset)")
        target.name = "diagnostic-view-lifecycle-switch-target"
        target.lifetime = .keepAlways
        add(target)
        // Use XCTest's press path with the same 50 ms down/up timing measured for a tap.
        let switchOffset = CGVector(dx: (actuator.x - switchFrame.minX) / switchFrame.width,
                                    dy: (actuator.y - switchFrame.minY) / switchFrame.height)
        toggle.coordinate(withNormalizedOffset: switchOffset).press(forDuration: 0.05)
        Thread.sleep(forTimeInterval: 0.5)
        let after = try conditionalState(app, toggle)
        try retain([before, after], named: "conditional-content")
        XCTAssertEqual(before, ConditionalState(switchOn: true, branch: "on"))
        XCTAssertEqual(after, ConditionalState(switchOn: false, branch: "off"))
    }

    @MainActor
    func testElapsedTime() throws {
        let (app, _) = try openIfElse()
        Thread.sleep(forTimeInterval: 1)
        let start = try timers(in: app)
        Thread.sleep(forTimeInterval: 4)
        let end = try timers(in: app)
        let observations = ["@State": [start.state, end.state], "onAppear": [start.appearance, end.appearance]]
        try retain(observations, named: "elapsed-time")
        XCTAssertGreaterThan(end.state, start.state, "viewLifecycle.stateTimer")
        XCTAssertGreaterThan(end.appearance, start.appearance, "viewLifecycle.appearanceTimer")
    }

    private func retain<T: Encodable>(_ evidence: T, named journey: String) throws {
        let data = try JSONEncoder().encode(evidence)
        let attachment = XCTAttachment(data: data, uniformTypeIdentifier: "public.json")
        attachment.name = "ViewLifecycle.\(journey)"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    @MainActor
    private func conditionalState(_ app: XCUIApplication, _ toggle: XCUIElement) throws -> ConditionalState {
        guard let value = toggle.value as? String, ["0", "1"].contains(value) else {
            throw ObservationError.switchUnavailable
        }
        return ConditionalState(switchOn: value == "1", branch: try monitorLabels(in: app).branch)
    }

    @MainActor
    private func openIfElse() throws -> (XCUIApplication, XCUIElement) {
        let app = XCUIApplication(bundleIdentifier: "net.oleb.ViewLifecycle")
        app.launch()
        // Target the navigation button rather than its nested label.
        let entry = app.buttons.matching(identifier: "if/else")
        guard entry.firstMatch.waitForExistence(timeout: 3), entry.count == 1 else {
            throw ObservationError.navigationUnavailable
        }
        let rowFrame = entry.firstMatch.frame
        let appFrame = app.frame
        guard !rowFrame.isEmpty, !appFrame.isEmpty, appFrame.contains(rowFrame) else {
            throw ObservationError.navigationUnavailable
        }
        // XCTest snapshots can report the row and app at different scales after relaunch.
        // Anchor the tap to the row so XCTest resolves both the frame and its center.
        entry.firstMatch.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        let switches = app.switches.matching(identifier: "if/else toggle")
        guard switches.firstMatch.waitForExistence(timeout: 3), switches.count == 1 else {
            throw ObservationError.switchUnavailable
        }
        return (app, switches.firstMatch)
    }

    @MainActor
    private func monitorLabels(in app: XCUIApplication) throws -> (branch: String, state: String, appearance: String) {
        let labels = app.staticTexts.allElementsBoundByIndex.map(\.label)
        let states = labels.indices.filter { labels[$0] == "@State" }
        guard states.count == 1, let index = states.first, index > 0,
              index + 4 < labels.count, labels[index + 2] == "onAppear",
              labels[index + 4] == "onDisappear" else {
            throw ObservationError.lifecycleCardUnavailable
        }
        return (labels[index - 1], labels[index + 1], labels[index + 3])
    }

    @MainActor
    private func timers(in app: XCUIApplication) throws -> (state: Int, appearance: Int) {
        let labels = try monitorLabels(in: app)
        guard let state = seconds(labels.state), let appearance = seconds(labels.appearance) else {
            throw ObservationError.lifecycleCardUnavailable
        }
        return (state, appearance)
    }

    private func seconds(_ label: String) -> Int? {
        guard label.hasSuffix(" ago") else { return nil }
        let components = label.dropLast(4).split(separator: ":", omittingEmptySubsequences: false)
        guard components.count == 2, let minutes = Int(components[0]), minutes >= 0,
              components[1].count == 2, let seconds = Int(components[1]), (0..<60).contains(seconds),
              minutes <= (Int.max - seconds) / 60 else { return nil }
        return minutes * 60 + seconds
    }

    private struct ConditionalState: Codable, Equatable {
        let switchOn: Bool
        let branch: String
    }

    private enum ObservationError: Error {
        case navigationUnavailable
        case switchUnavailable
        case lifecycleCardUnavailable
    }
}
