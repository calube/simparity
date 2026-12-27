import Foundation
import XCTest

/// Run each journey against a freshly installed, unchanged app on its own simulator.
final class HabitTrackingUITests: XCTestCase {
    private let target = "SimParity Habit"
    private let control = "Untouched Habit"

    @MainActor
    func testSaveThenRelaunch() throws {
        let app = XCUIApplication(bundleIdentifier: "com.bozdemir.HabitTracking")
        defer { retainHierarchy(app) }
        app.launch()
        let empty = try entries(target, in: app)
        try create(target, in: app)
        let saved = try entries(target, in: app)
        app.terminate()
        app.launch()
        let relaunched = try entries(target, in: app)
        let observation = [empty, saved, relaunched]
        try retain(["listEntries": observation], as: "save")
        XCTAssertEqual(observation, [0, 1, 1], "habittracking.save")
    }

    @MainActor
    func testCompletionThenRelaunch() throws {
        let app = XCUIApplication(bundleIdentifier: "com.bozdemir.HabitTracking")
        defer { retainHierarchy(app) }
        app.launch()
        try create(control, in: app)
        try create(target, in: app)
        try open(control, in: app)
        let controlBefore = try detail(control, in: app)
        app.terminate()
        app.launch()

        try open(target, in: app)
        let before = try detail(target, in: app)
        let increment = try onlyVisible(app.steppers.buttons.matching(identifier: "Increment"))
        increment.tap()
        Thread.sleep(forTimeInterval: 0.5)
        increment.tap()
        Thread.sleep(forTimeInterval: 0.5)
        let updated = try detail(target, in: app)
        app.terminate()
        app.launch()
        try open(target, in: app)
        let relaunched = try detail(target, in: app)
        app.terminate()
        app.launch()
        try open(control, in: app)
        let controlAfter = try detail(control, in: app)

        let result = ["target": [before, updated, relaunched], "control": [controlBefore, controlAfter]]
        try retain(result, as: "completion")
        let expected = [
            "target": [0, 2, 2].map { Detail(title: target, count: $0) },
            "control": [0, 0].map { Detail(title: control, count: $0) }
        ]
        XCTAssertEqual(result, expected, "habittracking.completion")
    }

    @MainActor
    private func rootList(_ app: XCUIApplication) throws -> XCUIElement {
        _ = try onlyVisible(app.navigationBars.matching(identifier: "Habit Tracker"))
        return try onlyVisible(app.collectionViews)
    }

    @MainActor
    private func entries(_ title: String, in app: XCUIApplication) throws -> Int {
        try rootList(app).staticTexts.matching(identifier: title)
            .allElementsBoundByIndex.filter(\.isHittable).count
    }

    @MainActor
    private func open(_ title: String, in app: XCUIApplication) throws {
        try onlyVisible(rootList(app).staticTexts.matching(identifier: title)).tap()
    }

    @MainActor
    private func create(_ title: String, in app: XCUIApplication) throws {
        _ = try rootList(app)
        let toolbar = try onlyVisible(app.navigationBars.matching(identifier: "Habit Tracker"))
        try onlyVisible(toolbar.buttons).tap()
        let field = try onlyVisible(app.textFields.matching(identifier: "Habit"))
        field.tap()
        var remaining = title[...]
        while !remaining.isEmpty {
            let chunk = remaining.prefix(4)
            field.typeText(String(chunk))
            remaining = remaining.dropFirst(chunk.count)
        }
        let entered = field.value as? String
        guard entered == title else { throw ObservationError.incompleteInput(expected: title, entered: entered) }
        try onlyVisible(app.buttons.matching(identifier: "Save")).tap()
        Thread.sleep(forTimeInterval: 1)
    }

    @MainActor
    private func detail(_ title: String, in app: XCUIApplication) throws -> Detail {
        _ = try onlyVisible(app.staticTexts.matching(NSPredicate(format: "label ==[c] %@", "Habit Completion Count")))
        let observedTitle = try onlyVisible(app.staticTexts.matching(identifier: title)).label
        let other = title == target ? control : target
        guard !app.staticTexts.matching(identifier: other).allElementsBoundByIndex.contains(where: \.isHittable)
        else { throw ObservationError.ambiguous }
        // XCTest reports the Stepper summary separately from its tappable increment button.
        let steppers = app.steppers
        guard steppers.firstMatch.waitForExistence(timeout: 3) else { throw ObservationError.unavailable }
        let matches = steppers.allElementsBoundByIndex
        guard matches.count == 1, let stepper = matches.first else { throw ObservationError.ambiguous }
        let incrementButtons = stepper.buttons.matching(identifier: "Increment").allElementsBoundByIndex
        guard incrementButtons.filter(\.isHittable).count == 1 else { throw ObservationError.ambiguous }
        let labels = [stepper.label, stepper.value as? String] +
            stepper.staticTexts.allElementsBoundByIndex.filter(\.isHittable).map { Optional($0.label) }
        let values = Set(labels.compactMap { $0.flatMap { Int($0) } })
        guard values.count == 1, let count = values.first else { throw ObservationError.ambiguous }
        return Detail(title: observedTitle, count: count)
    }

    @MainActor
    private func onlyVisible(_ query: XCUIElementQuery) throws -> XCUIElement {
        guard query.firstMatch.waitForExistence(timeout: 3) else { throw ObservationError.unavailable }
        let matches = query.allElementsBoundByIndex.filter(\.isHittable)
        guard matches.count == 1, let element = matches.first else { throw ObservationError.ambiguous }
        return element
    }

    @MainActor
    private func retainHierarchy(_ app: XCUIApplication) {
        let attachment = XCTAttachment(string: app.debugDescription)
        attachment.name = "diagnostic-habittracking-hierarchy"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    private func retain<T: Encodable>(_ value: T, as journey: String) throws {
        let attachment = XCTAttachment(data: try JSONEncoder().encode(value), uniformTypeIdentifier: "public.json")
        attachment.name = "HabitTracking.\(journey)"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    private struct Detail: Codable, Equatable {
        let title: String
        let count: Int
    }

    private enum ObservationError: Error {
        case unavailable
        case ambiguous
        case incompleteInput(expected: String, entered: String?)
    }
}
