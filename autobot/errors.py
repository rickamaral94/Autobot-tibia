class InputCancelled(ValueError):
    pass

class InputFocusLost(InputCancelled):
    pass

class WaitingForGame(ValueError):
    pass
