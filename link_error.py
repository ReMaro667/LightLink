class Problem(Exception):
    def __init__(self, status, text):
        self.status, self.text = status, text
