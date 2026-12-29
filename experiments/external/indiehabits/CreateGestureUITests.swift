import Foundation
import XCTest

final class CreateGestureUITests: XCTestCase {
    @MainActor
    func testCreateWithNavigationGesture() throws {
        try exerciseCreate(arguments: ["-navigation-gesture"])
    }

    @MainActor
    func testCreateWithContentGesture() throws {
        try exerciseCreate(arguments: [])
    }

    @MainActor
    func testDragWithinCreate() throws {
        try exerciseCreate(arguments: ["-navigation-gesture", "-drag-create"])
    }

    @MainActor
    private func exerciseCreate(arguments: [String]) throws {
        let app = XCUIApplication()
        app.launchArguments = arguments
        app.launch()
        app.buttons["Add Habit"].tap()
        let field = app.textFields["What do you want to get better at?"]
        guard field.waitForExistence(timeout: 3), field.isHittable else { throw SetupError.fieldUnavailable }
        field.tap()
        let title = "SimParityComplete"
        var remaining = title[...]
        while !remaining.isEmpty {
            let chunk = remaining.prefix(4)
            field.typeText(String(chunk))
            remaining = remaining.dropFirst(chunk.count)
        }
        let keyboard = app.keyboards.firstMatch
        let preview = app.staticTexts["Creativity, inspiration, ideas"]
        let viewport = app.frame
        guard field.value as? String == title, keyboard.exists, preview.exists,
              viewport.contains(preview.frame), preview.frame.maxY <= keyboard.frame.minY
        else { throw SetupError.previewUnavailable }
        let offset = CGVector(dx: (preview.frame.midX - viewport.minX) / viewport.width,
                              dy: (preview.frame.midY - viewport.minY) / viewport.height)
        app.coordinate(withNormalizedOffset: offset).tap()
        guard keyboard.waitForNonExistence(timeout: 3), field.value as? String == title
        else { throw SetupError.keyboardStillVisible }
        let create = app.buttons["Create"]
        guard create.waitForExistence(timeout: 3), create.isHittable, create.isEnabled
        else { throw SetupError.createUnavailable }
        if arguments.contains("-drag-create") {
            guard create.frame.width >= 40, viewport.contains(create.frame)
            else { throw SetupError.createUnavailable }
            let start = create.coordinate(withNormalizedOffset: CGVector(dx: 0.25, dy: 0.5))
            let end = create.coordinate(withNormalizedOffset: CGVector(dx: 0.75, dy: 0.5))
            start.press(forDuration: 0.12, thenDragTo: end)
        } else {
            create.press(forDuration: 0.12)
        }
        Thread.sleep(forTimeInterval: 1)
        let dismissed = app.navigationBars["Add Habit"].waitForNonExistence(timeout: 3)
        let saved = dismissed && app.staticTexts["saved-count"].label == "1"
        XCTAssertTrue(saved, "create.navigationButton")
    }

    private enum SetupError: Error {
        case fieldUnavailable, previewUnavailable, keyboardStillVisible, createUnavailable
    }
}
