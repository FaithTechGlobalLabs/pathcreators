In the current directory, do exactly this, using your tools:

1. Create `hello.py` with a function `greet(name)` that returns `"Hello, {name}!"`, and a
   `if __name__ == "__main__":` block that prints `greet("PathCreators")`.
2. Run it with `python3 hello.py`.
3. Edit `greet` so it returns `"Hello, {name}! Welcome to the build."`.
4. Create `test_hello.py` that imports `greet`, asserts
   `greet("x") == "Hello, x! Welcome to the build."`, and prints `BUILD-TASK-OK`.
   Run it with `python3 test_hello.py`.
5. When the test passes, reply with the single line `BUILD-TASK-COMPLETE`.
