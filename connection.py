# NatNetConnection owns the plugin's NatNet connection to Motive.
# - Connecting/disconnecting
# - Sends Motive the plugin's streaming settings
# - Requests Motive's asset descriptions and frame rate
# - Sets the frame received listener functions

import ipaddress
import struct
from time import sleep, time
from .Modified_NatNetClient import NatNetClient

# how long Start Connection waits for Motive to answer
SERVER_TIMEOUT_SECONDS = 3.0

# Motive's streaming settings that the plugin sets when it connects
MOTIVE_SETTINGS = (
    "SetProperty,,Rigid Bodies,true",
    "SetProperty,,Skeletons,true",
    "SetProperty,,Trained Markerset Markers,false",
    "SetProperty,,Trained Markerset Bones,false",
    "SetProperty,,Devices,false",
    "SetProperty,,Skeleton Coordinates,Local",
    "SetProperty,,Bone Naming Convention,FBX",
    "SetProperty,,Up Axis,Y-Axis",
)


class NatNetConnection:
    """Owns the NatNet client while the plugin is connected to Motive."""

    def __init__(self):
        # the NatNet client, or None when not connected
        self.client = None

    @property
    def assets(self):
        """Motive scene asset descriptions as NatNet last received them."""
        if self.client is None:
            return {}
        return self.client.desc_dict

    def connect(self, client_address, server_address):
        """Starts NatNet connection and applies the plugin's streaming settings.
        Returns None once connected, otherwise returns an error message."""
        for label, address in (("Client", client_address), ("Server", server_address)):
            try:
                ipaddress.ip_address(address)
            except ValueError:
                return f"{label} IP is not valid"

        self.client = NatNetClient()
        try:
            self.client.set_client_address(client_address)
            self.client.set_server_address(server_address)
            self.client.set_use_multicast(True)

            if not self.client.run():
                self.client = None
                return (
                    f"Couldn't open a connection on Client IP {client_address}. "
                    "Check that it's this computer's IP address."
                )
            if not self.wait_for_server():
                self.disconnect()
                return (
                    f"Motive didn't respond at Server IP {server_address}. "
                    "Check that Motive is running and streaming."
                )

            for command in MOTIVE_SETTINGS:
                self.client.send_command(command)
        except Exception:
            # stops the NatNet threads if they started before the error
            if self.client.command_thread is not None:
                self.client.shutdown()
            self.client = None
            raise
        return None

    def wait_for_server(self):
        """Waits for Motive's answer to the connect request, then returns result."""
        deadline = time() + SERVER_TIMEOUT_SECONDS
        while not self.client.connected() and time() < deadline:
            sleep(0.01)
        return self.client.connected()

    def disconnect(self):
        """Stops the NatNet threads and drops the client."""
        if self.client is not None:
            self.client.shutdown()
            self.client = None

    def set_frame_listener(self, listener):
        """Sets the function the NatNet data thread calls with each frame.
        None ignores incoming frames."""
        self.client.data_listener = listener

    def stream_markers(self, enabled):
        """Turns Motive's streaming of asset markers on or off."""
        value = "true" if enabled else "false"
        self.client.send_command(f"SetProperty,,Asset Markers,{value}")

    def request_data_descriptions(self):
        """Requests fresh asset descriptions from Motive."""
        self.client.send_modeldef_command()

    def request_frame_rate(self):
        """Asks Motive for its frame rate. Motive answers with a 4-byte float.
        Returns None if no answer arrives within a second."""
        self.client.command_response = None
        self.client.send_command("FrameRate")
        deadline = time() + 1.0
        while self.client.command_response is None and time() < deadline:
            sleep(0.01)
        if self.client.command_response is None:
            return None
        (frame_rate,) = struct.unpack("<f", self.client.command_response)
        return frame_rate


# NatNet connection singleton
natnet = NatNetConnection()
