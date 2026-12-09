import webview

class API:
    def calculate(self, a, b):
        r = float(a) + float(b)
        print(r)
        return r


if __name__ == "__main__":
    api = API()

    window = webview.create_window(
        title="Kowalski",
        url="../frontend/html/index.html",
        js_api=api,
        width=1000,
        height=700,
        min_size=(600, 400)
    )

    webview.start(debug=True)