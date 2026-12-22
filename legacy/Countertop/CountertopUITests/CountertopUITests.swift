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
        XCTAssertTrue(app.staticTexts["Orders: 1"].exists)
        XCTAssertTrue(app.staticTexts["Pickup #104"].exists)
        XCTAssertFalse(app.buttons["submit"].exists)
    }
}
