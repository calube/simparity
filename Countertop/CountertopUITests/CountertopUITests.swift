import Foundation
import XCTest

final class CountertopUITests: XCTestCase {
    @MainActor
    func testRetryKeepsOneOrder() {
        let app = XCUIApplication()
        app.launch()
        XCTAssertTrue(app.staticTexts["Your order"].waitForExistence(timeout: 3))
        app.buttons["submit"].tap()
        XCTAssertTrue(app.staticTexts["No reply yet"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.staticTexts["Orders: 1"].exists)
        app.buttons["submit"].tap()
        XCTAssertTrue(app.staticTexts["Order confirmed"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.staticTexts["Attempts: 2"].exists)
        XCTAssertTrue(app.staticTexts["Orders: 1"].exists, "retry.orderCount")
        XCTAssertTrue(app.staticTexts["Pickup #104"].exists)
        XCTAssertFalse(app.buttons["submit"].exists)
    }

    @MainActor
    func testTimerAdvances() {
        checkTimer(inStack: false)
    }

    @MainActor
    func testTimerInStack() {
        checkTimer(inStack: true)
    }

    @MainActor
    func testDirectTimerInStack() {
        checkTimer(inStack: true, direct: true)
    }

    @MainActor
    private func checkTimer(inStack: Bool, direct: Bool = false) {
        let app = XCUIApplication()
        var args = ["-timer-probe"]
        if inStack { args.append("-in-stack") }
        if direct { args.append("-direct") }
        app.launchArguments = args
        app.launch()
        guard app.staticTexts["elapsed"].waitForExistence(timeout: 3) else {
            return XCTFail("timer.missingAtStart")
        }
        let start = app.staticTexts["elapsed"].label
        guard !start.isEmpty else { return XCTFail("timer.emptyAtStart") }

        // Wait in the UI test process. The app's own clock and run loop stay active.
        Thread.sleep(forTimeInterval: 4)
        guard app.staticTexts["elapsed"].exists else { return XCTFail("timer.missingAtEnd") }
        let end = app.staticTexts["elapsed"].label
        guard !end.isEmpty else { return XCTFail("timer.emptyAtEnd") }
        print("timer.sample direct=\(direct) inStack=\(inStack) before=[\(start)] after=[\(end)]")
        XCTAssertNotEqual(start, end, "timer.didNotAdvance")
    }

    @MainActor
    func testConditionalStateResets() {
        let app = XCUIApplication()
        app.launchArguments = ["-conditional-probe"]
        app.launch()
        XCTAssertTrue(app.staticTexts["Count: 0"].waitForExistence(timeout: 3))
        app.buttons["increment"].tap()
        XCTAssertTrue(app.staticTexts["Count: 1"].waitForExistence(timeout: 3))
        app.buttons["toggle"].tap()
        XCTAssertTrue(app.staticTexts["Counter removed"].waitForExistence(timeout: 3))
        XCTAssertFalse(app.buttons["increment"].exists)
        app.buttons["toggle"].tap()
        XCTAssertTrue(app.staticTexts["Count: 0"].waitForExistence(timeout: 3))
        XCTAssertFalse(app.staticTexts["Count: 1"].exists)
    }
}
