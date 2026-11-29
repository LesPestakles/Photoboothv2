from .base import CameraBackend, CameraError


def create_camera_backend(backend_name: str, device_index: int = 0, **options) -> CameraBackend:
    """Instancie le backend caméra demandé par la configuration.

    backend_name: "digicamcontrol" | "gphoto2" | "webcam"
    """
    if backend_name == "digicamcontrol":
        from config import config
        from .digicamcontrol import DigiCamControlBackend
        return DigiCamControlBackend(
            host=options.get("host", config.get("digicamcontrol_host")),
            install_dir=options.get("install_dir", config.get("digicamcontrol_dir")),
            autofocus=options.get("autofocus", config.get("digicamcontrol_autofocus")),
            live_view=options.get("live_view", config.get("live_view_enabled")),
            minimize_live_view=options.get("minimize_live_view", config.get("live_view_minimize")),
            live_capture=options.get("live_capture", config.get("live_view_keep_on_capture")),
            live_clean=options.get("live_clean", config.get("live_view_clean")),
            live_enhance=options.get("live_enhance", config.get("live_view_enhance")),
            autostart=options.get("autostart", config.get("digicamcontrol_autostart")))
    if backend_name == "gphoto2":
        from .gphoto2_backend import GPhoto2Backend
        return GPhoto2Backend()
    if backend_name == "webcam":
        from .webcam_dummy import WebcamBackend
        return WebcamBackend(device_index)
    raise ValueError(f"Backend caméra inconnu : {backend_name}")
