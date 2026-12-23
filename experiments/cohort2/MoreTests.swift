
    @MainActor
    private func see(_ app: XCUIApplication, _ label: String) {
        XCTAssertTrue(app.staticTexts[label].waitForExistence(timeout: 3), "missing \(label)")
    }

    @MainActor
    private func tap(_ app: XCUIApplication, _ name: String) {
        let button = app.buttons[name]
        guard button.waitForExistence(timeout: 3) else { return XCTFail("missing button \(name)") }
        button.tap()
    }

    @MainActor
    func testSiblingState() {
        let app = pilot("basket")
        see(app, "Pears: 0")
        tap(app, "addApples")
        see(app, "Apples: 1")
        see(app, "Pears: 0")
    }

    @MainActor
    func testReorderedIdentity() {
        let app = pilot("basket")
        see(app, "First: Apples")
        tap(app, "addApples")
        see(app, "Apples: 1")
        tap(app, "reverse")
        see(app, "First: Pears")
        see(app, "Apples: 1")
        see(app, "Pears: 0")
    }

    @MainActor
    func testInsertedIdentity() {
        let app = pilot("basket")
        tap(app, "addPears")
        see(app, "Pears: 1")
        tap(app, "insert")
        see(app, "First: Limes")
        see(app, "Limes: 0")
        see(app, "Pears: 1")
    }

    @MainActor
    func testChildBinding() {
        let app = pilot("basket")
        see(app, "Guests: 1")
        tap(app, "increase")
        see(app, "Guests: 2")
        XCTAssertFalse(app.staticTexts["Guests: 1"].exists)
    }

    @MainActor
    func testHorizontalOrder() {
        let app = pilot("ticket")
        let left = app.staticTexts["item"]
        let right = app.staticTexts["total"]
        XCTAssertTrue(left.waitForExistence(timeout: 3))
        XCTAssertTrue(right.waitForExistence(timeout: 3))
        XCTAssertGreaterThan(left.frame.width, 0)
        XCTAssertGreaterThan(right.frame.width, 0)
        XCTAssertLessThan(left.frame.maxX, right.frame.minX)
        XCTAssertLessThan(abs(left.frame.midY - right.frame.midY), 2)
    }

    @MainActor
    func testUnicodeLabel() {
        let app = pilot("ticket")
        let status = app.staticTexts["status"]
        XCTAssertTrue(status.waitForExistence(timeout: 3))
        XCTAssertEqual(status.label, "Not paid")
        tap(app, "pay")
        XCTAssertEqual(status.label, "Café ☕️")
    }

    @MainActor
    func testAccessibleName() {
        let app = pilot("ticket")
        let button = app.buttons["pay"]
        XCTAssertTrue(button.waitForExistence(timeout: 3))
        XCTAssertEqual(button.label, "Complete purchase")
    }

    @MainActor
    func testLiveSuffix() {
        let app = pilot("ticket")
        let eta = app.staticTexts["eta"]
        XCTAssertTrue(eta.waitForExistence(timeout: 3))
        let first = eta.label
        Thread.sleep(forTimeInterval: 4)
        XCTAssertTrue(eta.exists)
        let last = eta.label
        for value in [first, last] {
            XCTAssertTrue(value.hasPrefix("ETA "))
            XCTAssertTrue(value.hasSuffix(" · 2 guests"))
        }
        XCTAssertNotEqual(first, last, "text.liveSuffix")
    }

    @MainActor
    func testPushValue() {
        let app = pilot("details")
        see(app, "Home None")
        tap(app, "details")
        see(app, "Receipt 104")
    }

    @MainActor
    func testProgrammaticPop() {
        let app = pilot("details")
        tap(app, "details")
        see(app, "Receipt 104")
        tap(app, "return")
        see(app, "Home Visited")
        XCTAssertFalse(app.staticTexts["Receipt 104"].exists)
    }

    @MainActor
    func testCoverReturn() {
        let app = pilot("details")
        tap(app, "cover")
        tap(app, "accept")
        see(app, "Home Accepted")
        XCTAssertFalse(app.buttons["accept"].exists)
    }

    @MainActor
    func testAlertCancel() {
        let app = pilot("details")
        tap(app, "discard")
        tap(app, "Keep editing")
        see(app, "Home Kept")
    }

    @MainActor
    func testAppearanceOnRemount() {
        let app = pilot("work")
        see(app, "Appeared 1")
        tap(app, "mount")
        see(app, "Stopped")
        tap(app, "mount")
        see(app, "Appeared 2")
    }

    @MainActor
    func testTaskStarts() {
        let app = pilot("work")
        see(app, "Worker 1")
        see(app, "Finished 1")
    }

    @MainActor
    func testTaskRestart() {
        let app = pilot("work")
        see(app, "Finished 1")
        tap(app, "reload")
        see(app, "Finished 2")
        see(app, "Appeared 1")
    }

    @MainActor
    func testChangeDelivery() {
        let app = pilot("work")
        see(app, "Changes 0")
        tap(app, "reload")
        see(app, "Changes 1")
        tap(app, "reload")
        see(app, "Changes 2")
    }

    @MainActor
    private func restart(_ app: XCUIApplication) {
        see(app, "Edited")
        app.terminate()
        app.launch()
        see(app, "Fresh")
        XCTAssertFalse(app.staticTexts["Edited"].exists)
    }

    @MainActor
    func testLastWriteWins() {
        let app = pilot("preferences")
        see(app, "Quantity 0")
        tap(app, "two")
        see(app, "Quantity 2")
        tap(app, "three")
        see(app, "Quantity 3")
        restart(app)
        see(app, "Quantity 3")
    }

    @MainActor
    func testStoredUnicode() {
        let app = pilot("preferences")
        see(app, "Name Guest")
        tap(app, "name")
        see(app, "Name Zoë 🍐")
        restart(app)
        see(app, "Name Zoë 🍐")
    }

    @MainActor
    func testRemoveDefault() {
        let app = pilot("preferences")
        see(app, "Last None")
        tap(app, "saveOrder")
        see(app, "Last 104")
        restart(app)
        see(app, "Last 104")
        tap(app, "clear")
        restart(app)
        see(app, "Last None")
    }

    @MainActor
    func testIndependentKeys() {
        let app = pilot("preferences")
        see(app, "Seat 10")
        see(app, "Guests 0")
        tap(app, "move")
        see(app, "Seat 12")
        tap(app, "addGuests")
        see(app, "Guests 2")
        restart(app)
        see(app, "Seat 12")
        see(app, "Guests 2")
    }
