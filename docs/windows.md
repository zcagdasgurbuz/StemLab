# Windows x64 builds

## Running a ZIP build

Extract the whole ZIP into a short, writable directory and run **StemLab.exe**. Keep the folder together. Windows needs WebView2. Python, the prebuilt interface, CPU and DirectML support, and the uv installer are included. No global Python or Node.js installation is needed. To check the archive against its companion checksum, use `Get-FileHash .\StemLab-0.1.2-alpha-windows-x64.zip -Algorithm SHA256`.

The application uses the same project list and settings as a source checkout under the same Windows account. Close the other instance before starting. Optional model environments, weights and the launcher log live under the extracted folder's `Cache`. Choose the final install location before setting up optional models. Use **Models > Setup** to install the separator, then **Browse** to choose a model. This step requires internet access. Keep project backups separate from the application folder.

Run the executable with `--self-test` to check an installation. It opens a hidden WebView2 window and uses a disposable project. The exit code is zero on success. See `Cache\launcher.log` before restarting the app.

## Building from a clean checkout

Use a Windows x64 desktop with WebView2, the .NET Framework 4.x C# compiler, Node.js 24 and a bootstrap Python with pip. Run from the repository root. The build uses a dedicated uv-managed Python so it does not package a developer's site-packages.

```powershell
py -m pip install --no-deps --target Cache\separator-packages uv==0.14.0
$uv = ".\Cache\separator-packages\bin\uv.exe"
$env:UV_PYTHON_INSTALL_DIR = "$PWD\Cache\python"
$env:UV_CACHE_DIR = "$PWD\Cache\uv"
& $uv python install 3.12.16
$python = & $uv python find --managed-python 3.12.16
& $python tools\build_windows.py
```

Once the exact Python and dependency packages are cached, add `--offline` to the last command. The script compiles the interface, builds the console-free launcher and installs the hash-pinned dependencies into a fresh staging directory. It extracts the resulting ZIP to a temporary sibling of the checkout, so the parent directory must be writable. The executable runs with only Windows System32 on PATH. It checks the desktop bridge, CPU inference, audio decoding and export, pitch shifting, basic analysis and Guitar Pro export. This does not exercise audio hardware or download AI models.

The ZIP and its SHA-256 file appear under `dist` after verification. They are local, unsigned artifacts. Building does not create a GitHub release. Before publishing, test on a clean machine and review the third-party notices and distribution requirements.

## Updating dependencies

After changing requirements, regenerate the Windows dependency lock and review its diff before rebuilding.

```powershell
& $uv pip compile --python $python --no-header --no-annotate --generate-hashes requirements.txt -o tools\windows.lock
```

The uv executable hash and expected Python version are pinned in `tools/build_windows.py`. Update those pins deliberately when changing toolchains. Add new runtime modules to the allowlist in that script.

## Pinning StemLab to the taskbar

Open **StemLab.exe**, then right-click the running StemLab icon and choose **Pin to taskbar**. If an older pin opens Python or creates a second icon, unpin that shortcut first. Pin again after moving the app folder.

## GitHub Actions

Pull requests targeting `main`, pushes to `main` and manual runs of **Actions > Windows build > Run workflow** run both test suites and build the ZIP on Windows. Open a successful run and download **StemLab-windows-x64** under **Artifacts** within 14 days. Extract the outer download to find the app ZIP and checksum. These runs never publish a release.

To publish, commit the desired version in `tools/VERSION` (for example `0.1.2-alpha`), push to main and check the resulting build on a clean machine. From that exact commit, run the following in PowerShell only when ready to publish.

```powershell
$tag = "v" + (Get-Content -Raw tools/VERSION).Trim()
git tag $tag
if ($LASTEXITCODE -eq 0) { git push origin "refs/tags/$tag" }
```

A matching version tag triggers a fresh build. A separate job verifies the downloaded checksum and publishes the ZIP and checksum with generated release notes. Versions with a hyphen are marked as prereleases. The workflow rejects mismatched tags and never replaces an existing release. If a build fails, inspect the Actions log before retrying.
