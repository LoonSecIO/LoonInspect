/// How often LoonInspect.app starts its server again by itself after a crash (AppDelegate.serverCrashed): three times
/// in any ten minutes. One more crash inside them leaves the server down and the reason on screen, so a server that
/// cannot stay up is not started for ever.
struct CrashRestarts {
    static let limit = 3
    static let minutes = 10
    private var recent: [ContinuousClock.Instant] = []

    /// How many of the restarts allowed so far still count.
    var count: Int { recent.count }

    /// Whether the server may be started again at `now`, which then counts as one of them.
    mutating func allow(at now: ContinuousClock.Instant = .now) -> Bool {
        recent.removeAll { now - $0 >= .seconds(Self.minutes * 60) }
        guard recent.count < Self.limit else { return false }
        recent.append(now)
        return true
    }
}
