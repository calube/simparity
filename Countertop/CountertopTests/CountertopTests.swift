import XCTest
@testable import Countertop

final class CountertopTests: XCTestCase {
    func testDifferentOrdersAreNotCollapsed() {
        var cafe = Cafe()
        let first = cafe.place(key: 7)
        let second = cafe.place(key: 8)
        XCTAssertNotEqual(first, second)
        XCTAssertEqual(cafe.place(key: 7), first)
        XCTAssertEqual(cafe.orderCount, 2)
    }

    func testLostResponseAndRetry() {
        var checkout = Checkout()
        checkout.submit()
        XCTAssertEqual(checkout.orderCount, 1)
        XCTAssertNil(checkout.receipt)
        checkout.submit()
        XCTAssertEqual(checkout.orderCount, 1, "retry.orderCount")
        XCTAssertEqual(checkout.receipt, 104)
        checkout.submit()
        XCTAssertEqual(checkout.attempts, 2)
    }
}
