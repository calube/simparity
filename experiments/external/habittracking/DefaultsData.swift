import Foundation

func read(_ defaults: UserDefaults, forKey key: String) -> Data? {
    defaults.data(forKey: key)
}
