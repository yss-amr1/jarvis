"""List audio devices: python -m jarvis.devices_cli"""
from jarvis.audio.devices import list_devices

if __name__ == "__main__":
    print(list_devices())
    print('\nPut part of a name (e.g. "Realtek") or an index in config.toml [audio].')
