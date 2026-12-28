def connect(kind: str, config: dict, secret: dict):
    if kind == "graph":
        from .graph import GraphConnector as cls
    elif kind == "ews":
        from .ews import EwsConnector as cls
    elif kind == "imap":
        from .imap import ImapConnector as cls
    else:
        raise ValueError(kind)
    return cls(config, secret)
