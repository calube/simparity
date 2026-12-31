private struct CreateTouchProbe: UIViewRepresentable {
    let scope: GestureScope
    let enabled: Bool
    let action: () -> Void

    func makeUIView(context: Context) -> CreateTouchButton {
        let button = CreateTouchButton(frame: .zero)
        button.setTitle("Create", for: .normal)
        button.setTitleColor(.systemBlue, for: .normal)
        button.addTarget(button, action: #selector(CreateTouchButton.traceCreateTouchUpInside), for: .touchUpInside)
        return button
    }

    func updateUIView(_ button: CreateTouchButton, context: Context) {
        button.scope = scope
        button.isEnabled = enabled
        button.action = action
    }
}

private final class CreateTouchButton: UIButton {
    var scope = GestureScope.content
    var action: (() -> Void)?
    private let trace = Logger(subsystem: "org.simparity.tap-diagnostic", category: "create")

    @objc func traceCreateTouchUpInside() {
        action?()
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        trace.notice("create.touch.began scope=\(self.scope.rawValue, privacy: .public)")
        super.touchesBegan(touches, with: event)
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        trace.notice("create.touch.ended scope=\(self.scope.rawValue, privacy: .public)")
        super.touchesEnded(touches, with: event)
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) {
        trace.notice("create.touch.cancelled scope=\(self.scope.rawValue, privacy: .public)")
        super.touchesCancelled(touches, with: event)
    }
}
