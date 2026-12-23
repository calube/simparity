
    @MainActor
    private func pilot(_ name: String) -> XCUIApplication {
        let app = XCUIApplication()
        app.launchArguments = ["-probe-" + name]
        app.launch()
        return app
    }

    @MainActor
    func testExplicitIdentityReset() {
        let app = pilot("identity")
        XCTAssertTrue(app.staticTexts["Count: 0"].waitForExistence(timeout: 3))
        app.buttons["increment"].tap()
        XCTAssertTrue(app.staticTexts["Count: 1"].waitForExistence(timeout: 3))
        app.buttons["replace"].tap()
        XCTAssertTrue(app.staticTexts["Generation 1"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.staticTexts["Count: 0"].waitForExistence(timeout: 3), "identity.reset")
        XCTAssertFalse(app.staticTexts["Count: 1"].exists)
    }

    @MainActor
    func testReceiptPercent() {
        let app = pilot("receipt")
        XCTAssertTrue(app.staticTexts["Order #104 · 50% paid"].waitForExistence(timeout: 3))
        app.buttons["next"].tap()
        XCTAssertTrue(app.staticTexts["Order #105 · 50% paid"].waitForExistence(timeout: 3), "text.percent")
        XCTAssertFalse(app.staticTexts["Order #104 · 50% paid"].exists)
    }

    @MainActor
    func testSheetDismissal() {
        let app = pilot("sheet")
        XCTAssertTrue(app.staticTexts["Waiting"].waitForExistence(timeout: 3))
        app.buttons["show"].tap()
        XCTAssertTrue(app.buttons["done"].waitForExistence(timeout: 3))
        app.buttons["done"].tap()
        XCTAssertTrue(app.staticTexts["Dismissed"].waitForExistence(timeout: 3), "sheet.callback")
        XCTAssertFalse(app.buttons["done"].exists)
    }

    @MainActor
    func testRemovalCallback() {
        let app = pilot("lifecycle")
        XCTAssertTrue(app.staticTexts["Mounted"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.staticTexts["Departures 0"].exists)
        app.buttons["remove"].tap()
        XCTAssertTrue(app.staticTexts["Departures 1"].waitForExistence(timeout: 3), "lifecycle.removal")
        XCTAssertFalse(app.staticTexts["Mounted"].exists)
    }

    @MainActor
    func testStoredPreference() {
        let app = pilot("storage")
        XCTAssertTrue(app.staticTexts["Pickup disabled"].waitForExistence(timeout: 3))
        app.buttons["save"].tap()
        XCTAssertTrue(app.staticTexts["Pickup enabled"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.staticTexts["Edited"].exists)
        app.terminate()
        app.launch()
        XCTAssertTrue(app.staticTexts["Fresh"].waitForExistence(timeout: 3))
        XCTAssertTrue(app.staticTexts["Pickup enabled"].waitForExistence(timeout: 3), "storage.relaunch")
        XCTAssertFalse(app.staticTexts["Pickup disabled"].exists)
    }
