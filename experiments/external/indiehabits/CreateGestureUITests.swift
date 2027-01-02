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
    func testCreateWithSimultaneousNavigationGesture() throws {
        try exerciseCreate(arguments: ["-simultaneous-navigation-gesture"])
    }

    @MainActor
    private func exerciseCreate(arguments: [String]) throws {
        let app = XCUIApplication()
        app.launchArguments = arguments
        app.launch()
        app.buttons["Add Habit"].tap()
        let field = app.textFields["What do you want to get better at?"]
        let exists = field.waitForExistence(timeout: 3)
        let hittable = exists && field.isHittable
        guard hittable else {
            let log = FileHandle.standardError
            try? log.write(contentsOf: Data("create.setup field_exists=\(exists) field_hittable=\(hittable)\n".utf8))
            try? log.write(contentsOf: Data("\(app.debugDescription)\n".utf8))
            throw SetupError.fieldUnavailable
        }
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
        let enteredTitle = field.value as? String
        guard enteredTitle == title else {
            let attachment = XCTAttachment(string: enteredTitle ?? "<unavailable>")
            attachment.name = "create.actual-title"
            attachment.lifetime = .keepAlways
            add(attachment)
            throw SetupError.titleUnavailable
        }
        guard keyboard.exists, preview.exists,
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
        create.press(forDuration: 0.12)
        Thread.sleep(forTimeInterval: 1)
        let dismissed = app.navigationBars["Add Habit"].waitForNonExistence(timeout: 3)
        let saved = dismissed && app.staticTexts["saved-count"].label == "1"
        XCTAssertTrue(saved, "create.navigationButton")
    }

    private enum SetupError: Error {
        case fieldUnavailable, titleUnavailable, previewUnavailable, keyboardStillVisible, createUnavailable
    }
}
