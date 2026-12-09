"""Funzioni di protocollo AVEbus e DominaPlus per AVE Cloud."""


def build_crc_avebus(hex_str: str) -> str:
    """Calcola il CRC a 16-bit ufficiale AVEbus."""
    crc = 0
    for i in range(0, len(hex_str), 2):
        byte_val = int(hex_str[i : i + 2], 16)
        crc += 255 - byte_val
    crc = (65535 - crc) & 0xFFFF
    return f"{crc:04X}"


def verify_crc_avebus(full_hex: str) -> bool:
    """Verifica che il frame AVEbus ricevuto non sia corrotto (Anti-Reset)."""
    if len(full_hex) < 8 or len(full_hex) % 2 != 0:
        return False
    body = full_hex[:-4]
    received_crc = full_hex[-4:].upper()
    return build_crc_avebus(body) == received_crc


def build_crc_ws(frame_str: str) -> str:
    """Calcola il CRC a 8-bit ufficiale WS_CONNECTION_buildCRC."""
    xor_val = 0
    for ch in frame_str:
        xor_val ^= ord(ch)
    csum = (0xFF - xor_val) & 0xFF
    return f"{csum:02X}"


def build_ws_frame(*parts: str) -> bytes:
    """Costruisce il frame DominaPlus."""
    body = "\x1d".join(parts)
    raw = f"\x02{body}\x03"
    return f"{raw}{build_crc_ws(raw)}\x04".encode("latin1")
