"""Initialize installed native DLLs before pytest can import GUI libraries."""
import importlib
import importlib.util
import json
from pathlib import Path
import sys

if __name__ == '__main__':
    if sys.platform == 'win32':
        for name in ('gmsh', 'pyccx'):
            if importlib.util.find_spec(name) is not None:
                # An installed but broken package must fail the child process;
                # it must not be converted into a missing-dependency skip.
                importlib.import_module(name)
    import pytest
    arguments = sys.argv[1:]
    plugins = []
    if '--anvil-collect-json' in arguments:
        index = arguments.index('--anvil-collect-json')
        output = Path(arguments[index+1])
        del arguments[index:index+2]
        class Inventory:
            def pytest_collection_finish(self, session):
                with output.open('x', encoding='utf-8') as stream:
                    json.dump([item.nodeid for item in session.items], stream)
        plugins.append(Inventory())
    raise SystemExit(pytest.main(arguments, plugins=plugins))
