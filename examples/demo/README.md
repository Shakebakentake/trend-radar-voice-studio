# Offline demo

Invented headlines from invented news outlets, so you can try the whole app without the internet.
Any resemblance to real stories is a coincidence; the links go to example.com.

From the project folder:

```powershell
$env:TREND_RADAR_HOME = "examples/demo"; python app.py
```

```bash
TREND_RADAR_HOME=examples/demo python app.py
```

Open http://127.0.0.1:8765 and click **Refresh feeds**. The demo keeps its own database in
`examples/demo/data/`, separate from your real one.
