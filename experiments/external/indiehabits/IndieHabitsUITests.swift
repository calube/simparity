import Foundation
import XCTest

final class IndieHabitsUITests: XCTestCase {
    private let bundleID = "com.saikatkumardey.indiehabits"
    private let saveTitle = "SimParitySave"
    private let completionTitle = "SimParityComplete"

    @MainActor
    func testSaveThenRelaunch() throws {
        let app = XCUIApplication(bundleIdentifier: bundleID)
        defer { retainHierarchy(app) }
        app.launch()
        try allowNotificationsIfPresent(app)
        let empty = try entries(saveTitle, in: .current, app: app)
        try create(saveTitle, in: app)
        let saved = try entries(saveTitle, in: .current, app: app)
        app.terminate()
        app.launch()
        let relaunched = try entries(saveTitle, in: .current, app: app)
        let counts = [empty, saved, relaunched]
        try retain(counts, as: "save")
        XCTAssertEqual(counts, [0, 1, 1], "indiehabits.save")
    }

    @MainActor
    func testCompletionThenRelaunch() throws {
        let app = XCUIApplication(bundleIdentifier: bundleID)
        defer { retainHierarchy(app) }
        app.launch()
        try allowNotificationsIfPresent(app)
        try create(completionTitle, in: app)
        app.terminate()
        app.launch()

        let before = try entries(completionTitle, in: .current, app: app)
        let list = try onlyVisible(app.collectionViews)
        let matches = rows(completionTitle, in: list)
        guard matches.count == 1, let row = matches.first else {
            throw ObservationError.invalid("Expected one completion row, found \(matches.count)")
        }
        let start = row.coordinate(withNormalizedOffset: CGVector(dx: 0.82, dy: 0.5))
        let finish = row.coordinate(withNormalizedOffset: CGVector(dx: 0.42, dy: 0.5))
        start.press(forDuration: 0.05, thenDragTo: finish)
        try onlyVisible(app.buttons.matching(identifier: "Complete"), description: "Complete swipe action").tap()
        Thread.sleep(forTimeInterval: 1)
        let current = try entries(completionTitle, in: .current, app: app)
        try select(.completed, in: app)
        let completed = try entries(completionTitle, in: .completed, app: app)
        app.terminate()
        app.launch()
        try select(.completed, in: app)
        let relaunched = try entries(completionTitle, in: .completed, app: app)

        let counts = [before, current, completed, relaunched]
        try retain(counts, as: "completion")
        XCTAssertEqual(counts, [1, 0, 1, 1], "indiehabits.completion")
    }

    private enum Tab: String {
        case current = "Current"
        case completed = "Completed"

        var emptyLabel: String {
            self == .current ? "Please add a habit." : "No habits completed yet."
        }
    }

    @MainActor
    private func select(_ tab: Tab, in app: XCUIApplication) throws {
        let button = try onlyVisible(app.tabBars.buttons.matching(NSPredicate(format: "label == %@", tab.rawValue)),
                                     description: "\(tab.rawValue) tab")
        button.tap()
    }

    @MainActor
    private func entries(_ title: String, in tab: Tab, app: XCUIApplication) throws -> Int {
        let navigationDeadline = ProcessInfo.processInfo.systemUptime + 3
        let addSheet = app.navigationBars.matching(identifier: "Add Habit").firstMatch
        guard addSheet.waitForNonExistence(timeout: max(0, navigationDeadline - ProcessInfo.processInfo.systemUptime)) else {
            throw ObservationError.invalid("Add Habit sheet did not dismiss before reading \(tab.rawValue)")
        }
        let bar = try onlyVisible(app.navigationBars, description: "\(tab.rawValue) navigation bar",
                                  timeout: max(0, navigationDeadline - ProcessInfo.processInfo.systemUptime))
        let heading = switch tab {
        case .current: NSPredicate(format: "label BEGINSWITH %@", "It's ")
        case .completed: NSPredicate(format: "label == %@", "Completed Habits")
        }
        _ = try onlyVisible(bar.staticTexts.matching(heading), description: "\(tab.rawValue) heading", within: bar.frame)
        let lists = app.collectionViews.allElementsBoundByIndex.filter(\.isHittable)
        let empty = app.staticTexts.matching(identifier: tab.emptyLabel)
            .allElementsBoundByIndex.filter { app.frame.intersects($0.frame) }
        if lists.isEmpty && empty.count == 1 { return 0 }
        guard lists.count == 1, let list = lists.first, empty.isEmpty else {
            throw ObservationError.invalid("\(tab.rawValue) list has \(lists.count) containers and \(empty.count) empty labels")
        }
        return rows(title, in: list).count
    }

    @MainActor
    private func rows(_ title: String, in list: XCUIElement) -> [XCUIElement] {
        let label = NSPredicate(format: "label == %@ OR label BEGINSWITH %@", title, title + ", ")
        let cells = list.cells.allElementsBoundByIndex
        if !cells.isEmpty {
            return cells.filter {
                $0.isHittable && (label.evaluate(with: $0) || $0.staticTexts.matching(label).count > 0
                    || $0.buttons.matching(label).count > 0)
            }
        }
        return list.buttons.matching(label).allElementsBoundByIndex.filter(\.isHittable)
    }

    @MainActor
    private func create(_ title: String, in app: XCUIApplication) throws {
        let empty = try onlyVisible(app.staticTexts.matching(identifier: Tab.current.emptyLabel),
                                    description: "Current empty label", within: app.frame)
        let frame = empty.frame
        let candidates = app.buttons.allElementsBoundByIndex.filter {
            $0.isHittable && $0.frame.minX >= frame.maxX
                && $0.frame.minY < frame.maxY && $0.frame.maxY > frame.minY
        }
        guard candidates.count == 1, let add = candidates.first else {
            throw ObservationError.invalid("Expected one Add button beside the empty-state text, found \(candidates.count)")
        }
        add.tap()
        let field = try onlyVisible(app.textFields.matching(identifier: "What do you want to get better at?"))
        field.tap()
        var remaining = title[...]
        while !remaining.isEmpty {
            let chunk = remaining.prefix(4)
            field.typeText(String(chunk))
            remaining = remaining.dropFirst(chunk.count)
        }
        guard let entered = field.value as? String, entered == title else {
            throw ObservationError.invalid("The title field did not contain \(title) before Create")
        }
        let viewport = app.frame
        let beforeDismissal = app.debugDescription
        var afterDismissal: String?
        do {
            if let keyboardTop = try Self.onscreenKeyboardTop(in: beforeDismissal, within: viewport) {
                let previews = app.staticTexts.matching(identifier: "Creativity, inspiration, ideas")
                    .allElementsBoundByIndex.map(\.frame).filter {
                        $0.width > 0 && $0.height > 0 && viewport.contains($0) && $0.maxY <= keyboardTop
                    }
                guard previews.count == 1, let preview = previews.first else {
                    throw ObservationError.invalid("Could not find the passive symbol preview above the keyboard")
                }
                let offset = CGVector(dx: (preview.midX - viewport.minX) / viewport.width,
                                      dy: (preview.midY - viewport.minY) / viewport.height)
                app.coordinate(withNormalizedOffset: offset).tap()
                let snapshot = app.debugDescription
                afterDismissal = snapshot
                guard try Self.onscreenKeyboardTop(in: snapshot, within: app.frame) == nil,
                      let entered = field.value as? String, entered == title else {
                    throw ObservationError.invalid("Tapping the preview did not dismiss the keyboard with the title intact")
                }
            }
            try onlyVisible(app.buttons.matching(identifier: "Create"),
                                description: "Create").press(forDuration: 0.12)
        } catch {
            retainHierarchy(beforeDismissal, named: "diagnostic-indiehabits-before-dismissal")
            if let afterDismissal {
                retainHierarchy(afterDismissal, named: "diagnostic-indiehabits-after-dismissal")
            }
            throw error
        }
        Thread.sleep(forTimeInterval: 1)
    }

    private static func onscreenKeyboardTop(in hierarchy: String, within screen: CGRect) throws -> CGFloat? {
        guard screen.width > 0, screen.height > 0,
              let subtree = hierarchy.range(of: "\nElement subtree:\n"),
              let root = hierarchy[subtree.upperBound...].split(whereSeparator: \.isNewline).first,
              root.trimmingCharacters(in: .whitespaces).hasPrefix("→Application,") else {
            throw ObservationError.invalid("Could not read the application hierarchy for keyboard visibility")
        }
        let geometry = #/^Keyboard, (?:0x[0-9a-fA-F]+, )?\{\{(-?[0-9]+(?:\.[0-9]+)?), (-?[0-9]+(?:\.[0-9]+)?)\}, \{([0-9]+(?:\.[0-9]+)?), ([0-9]+(?:\.[0-9]+)?)\}\}(?:,|$)/#
        var top: CGFloat?
        for row in hierarchy[subtree.upperBound...].split(whereSeparator: \.isNewline) {
            let element = row.trimmingCharacters(in: .whitespaces)
            guard element.hasPrefix("Keyboard,") else { continue }
            guard let match = element.prefixMatch(of: geometry),
                  let x = Double(match.1), let y = Double(match.2),
                  let width = Double(match.3), let height = Double(match.4) else {
                throw ObservationError.invalid("The keyboard in the accessibility snapshot has no readable frame")
            }
            let frame = CGRect(x: x, y: y, width: width, height: height)
            let overlap = screen.intersection(frame)
            if overlap.width > screen.width / 2 && overlap.height > 0 {
                top = min(top ?? overlap.minY, overlap.minY)
            }
        }
        return top
    }

    @MainActor
    private func allowNotificationsIfPresent(_ app: XCUIApplication) throws {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let promptLabel = NSPredicate(format: "label CONTAINS[c] %@",
                                      "Would Like to Send You Notifications")
        for host in [springboard, app] {
            let prompts = host.alerts.containing(promptLabel)
            if prompts.firstMatch.waitForExistence(timeout: 3) {
                let prompt = try onlyVisible(prompts)
                try pressCenter(of: onlyVisible(prompt.buttons.matching(identifier: "Allow")), in: host)
                return
            }
        }
    }

    @MainActor
    private func pressCenter(of button: XCUIElement, in host: XCUIApplication) throws {
        let viewport = host.frame
        let frame = button.frame
        let center = CGPoint(x: frame.midX, y: frame.midY)
        guard viewport.contains(center) else {
            throw ObservationError.invalid("Button center is outside its host viewport")
        }
        let offset = CGVector(dx: (center.x - viewport.minX) / viewport.width,
                              dy: (center.y - viewport.minY) / viewport.height)
        host.coordinate(withNormalizedOffset: offset).press(forDuration: 0.12)
    }

    @MainActor
    private func onlyVisible(_ query: XCUIElementQuery, description: String = "element",
                             within referenceFrame: CGRect? = nil, timeout: TimeInterval = 3) throws -> XCUIElement {
        guard query.firstMatch.waitForExistence(timeout: timeout) else {
            throw ObservationError.invalid("Could not find \(description)")
        }
        let candidates = query.allElementsBoundByIndex.filter {
            if let referenceFrame { return referenceFrame.intersects($0.frame) }
            return $0.isHittable
        }
        guard candidates.count == 1, let element = candidates.first else {
            throw ObservationError.invalid("Expected one visible \(description), found \(candidates.count)")
        }
        return element
    }

    @MainActor
    private func retainHierarchy(_ app: XCUIApplication) {
        retainHierarchy(app.debugDescription, named: "diagnostic-indiehabits-hierarchy")
    }

    @MainActor
    private func retainHierarchy(_ snapshot: String, named name: String) {
        let attachment = XCTAttachment(string: snapshot)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    private func retain(_ value: [Int], as journey: String) throws {
        let attachment = XCTAttachment(data: try JSONEncoder().encode(value), uniformTypeIdentifier: "public.json")
        attachment.name = "IndieHabits.\(journey)"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    private enum ObservationError: LocalizedError {
        case invalid(String)

        var errorDescription: String? {
            switch self {
            case .invalid(let reason): return reason
            }
        }
    }
}
