import Foundation

typealias JSON = [String: Any]

extension String {
    func ifEmpty(_ fallback: String) -> String { isEmpty ? fallback : self }
}

extension Dictionary where Key == String, Value == Any {
    func str(_ k: String) -> String {
        if let v = self[k] as? String { return v }
        if let v = self[k], !(v is NSNull) { return "\(v)" }
        return ""
    }
    func num(_ k: String) -> Double? {
        if let v = self[k] as? NSNumber { return v.doubleValue }
        if let v = self[k] as? Double { return v }
        if let v = self[k] as? Int { return Double(v) }
        return nil
    }
    func int(_ k: String) -> Int { Int(num(k) ?? 0) }
    func bool(_ k: String) -> Bool {
        if let v = self[k] as? Bool { return v }
        if let v = self[k] as? NSNumber { return v.boolValue }
        return false
    }
    func arr(_ k: String) -> [Any] { self[k] as? [Any] ?? [] }
    func strings(_ k: String) -> [String] { arr(k).map { "\($0)" } }
    func obj(_ k: String) -> JSON { self[k] as? JSON ?? [:] }
    func objs(_ k: String) -> [JSON] { arr(k).compactMap { $0 as? JSON } }
    func has(_ k: String) -> Bool {
        guard let v = self[k] else { return false }
        return !(v is NSNull)
    }
    func objDict(_ k: String) -> [String: JSON] {
        guard let d = self[k] as? JSON else { return [:] }
        var out: [String: JSON] = [:]
        for (kk, vv) in d { if let v = vv as? JSON { out[kk] = v } }
        return out
    }
}

func fmtBytes(_ n: Double) -> String {
    if n < 1024 { return "\(Int(n)) B" }
    if n < 1048576 { return String(format: "%.1f KB", n / 1024) }
    if n < 1073741824 { return String(format: "%.1f MB", n / 1048576) }
    return String(format: "%.2f GB", n / 1073741824)
}

func fmtTok(_ n: Double) -> String {
    if n >= 1_000_000_000 { return String(format: "%.2fB", n / 1_000_000_000) }
    if n >= 1_000_000 { return String(format: "%.1fM", n / 1_000_000) }
    if n >= 1_000 { return String(format: "%.1fK", n / 1_000) }
    return "\(Int(n))"
}

func fmtClock(_ ts: Double) -> String {
    if ts <= 0 { return "-" }
    let f = DateFormatter()
    f.dateFormat = "yyyy-MM-dd HH:mm"
    return f.string(from: Date(timeIntervalSince1970: ts))
}

func fmtAge(_ s: Double?) -> String {
    guard let s, s > 0 else { return "-" }
    if s < 60 { return "\(Int(s))s" }
    if s < 3600 { return "\(Int(s / 60))m" }
    if s < 86400 { return String(format: "%.1fh", s / 3600) }
    return String(format: "%.1fd", s / 86400)
}
