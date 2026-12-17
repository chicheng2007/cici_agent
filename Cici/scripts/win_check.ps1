Set-Location 'D:\piwork\Cici'
python -m pip install pyyaml --quiet 2>&1 | Select-Object -Last 2
python -c "import yaml; print('pyyaml ok ' + yaml.__version__)"
python -m cici --help 2>&1 | Select-Object -First 6
