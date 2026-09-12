from dataclasses import dataclass

from .config import AgentConfig


@dataclass(frozen=True)
class DeviceIdentity:
    device_id: str
    pc_number: str
    device_name: str
    lab_name: str

    @classmethod
    def from_config(cls, config: AgentConfig) -> "DeviceIdentity":
        if not config.device_id.strip():
            raise ValueError("device_id must not be empty")
        return cls(config.device_id, config.pc_number, config.device_name, config.lab_name)

    def as_dict(self) -> dict[str, str]:
        return {
            "device_id": self.device_id,
            "pc_number": self.pc_number,
            "device_name": self.device_name,
            "lab_name": self.lab_name,
        }
