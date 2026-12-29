# Quick test: does NameError from limitations.append inside try get caught?
try:
    limitations.append("test")
    print("No error")
except NameError as e:
    print("NameError caught:", e)
except Exception as e:
    print("Other exception caught:", type(e).__name__, e)
