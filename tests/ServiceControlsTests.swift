import Foundation

@main struct ServiceControlsTests {
    static func main() throws {
        var menu = MenuState()
        for state in ["Checking", "Unreachable", "Busy", "Stopped", "Ready"] {
            menu.state = state
            for action in ["start", "stop", "restart", "preview"] {
                let allowed = action == "preview" || (action == "start" ? state == "Stopped" : state == "Ready")
                precondition(menu.allows(action, updating: false) == allowed)
                precondition(!menu.allows(action, updating: true))
                menu.changing = true
                precondition(!menu.allows(action, updating: false))
                menu.changing = false
            }
        }
        let data = Data(#"{"items":[{"id":"a","kind":"adapter","name":"test","families":["sdxl"],"revision":"rev","path":"/tmp/test"}]}"#.utf8)
        let reply = try JSONDecoder().decode(MenuReply.self, from: data)
        let save = MenuRequest(action: "save", roots: ["/tmp"], selection: reply.items?.first)
        let decoded = try JSONDecoder().decode(MenuRequest.self, from: JSONEncoder().encode(save))
        precondition(decoded.selection?.revision == "rev")
        print("Service control tests passed")
    }
}
