import socket
import threading
import json
import os
from datetime import datetime
import time

from cryptography.fernet import Fernet, InvalidToken

CONFIG_FILE = "user_config.json"
HEADER_LENGTH = 10
RECONNECT_TIMEOUT = 120 


def load_user_info():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            return json.load(f)
    return None


def save_user_info(user_data):
    with open(CONFIG_FILE, 'w') as f:
        json.dump(user_data, f, indent=4)


def prompt_for_user_info():
    print("Welcome! Please set up your user profile.")
    user_data = {
        "firstname": input("Enter your first name: "),
        "lastname": input("Enter your last name: "),
        "username": input("Enter your username: "),
    }
    user_data["address"] = ""
    save_user_info(user_data)
    return user_data


def edit_user_info(user_data):
    print("\n--- Edit Profile ---")
    print("Current Information:")
    for key, value in user_data.items():
        if key != 'address':
            print(f"- {key.capitalize()}: {value}")

    while True:
        field = input("Enter the field you want to edit (firstname, lastname, username) or 'done' to finish: ").lower()
        if field == 'done':
            break
        if field in user_data and field != 'address':
            new_value = input(f"Enter new value for {field}: ")
            user_data[field] = new_value
            save_user_info(user_data)
            print(f"'{field}' updated successfully.")
        else:
            print("Invalid field. Please choose from 'firstname', 'lastname', 'username'.")
    print("--- Profile Updated ---")
    return user_data



def save_chat_history(username, chat_history):
    now = datetime.now()
    # Example filename: 2025-05-13-12-00.txt [cite: 18]
    filename = now.strftime("%Y-%m-%d-%H-%M-%S") + ".txt"
    with open(filename, 'w') as f:
        f.write(f"Chat history for {username} on {now.strftime('%Y-%m-%d at %H:%M:%S')}\n")
        f.write("=" * 40 + "\n")
        f.writelines(chat_history)
    print(f"Chat history saved to {filename}")


def generate_key():
    return Fernet.generate_key()


def get_cipher_suite(key):
    return Fernet(key)


def encrypt_message(cipher_suite, message):
    return cipher_suite.encrypt(message.encode('utf-8'))


def decrypt_message(cipher_suite, encrypted_message):
    return cipher_suite.decrypt(encrypted_message).decode('utf-8')


class P2PClient:
    def __init__(self, user_data, encryption_key):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.user_data = user_data
        self.peer_username = "Peer"
        self.chat_history = []
        self.is_connected = False
        self.is_running = True
        self.reconnecting = False
        self.message_buffer = []

        # Setup encryption
        if encryption_key:
            self.cipher = get_cipher_suite(encryption_key)
        else:
            self.cipher = None

    def _send_message(self, sock, message):
        if self.cipher:
            message_bytes = encrypt_message(self.cipher, message)
        else:
            message_bytes = message.encode('utf-8')

        header = f"{len(message_bytes):<{HEADER_LENGTH}}".encode('utf-8')
        sock.sendall(header + message_bytes)

    def _receive_message(self, sock):
        try:
            header = sock.recv(HEADER_LENGTH)
            if not len(header):
                return None

            message_length = int(header.decode('utf-8').strip())
            message_bytes = sock.recv(message_length)

            if self.cipher:
                try:
                    return decrypt_message(self.cipher, message_bytes)
                except InvalidToken:

                    print(
                        "Error: Cannot decrypt the message. It might be corrupted or the encryption keys don't match.")
                    print("The connection will be closed due to security concerns. [cite: 25]")
                    self.is_running = False
                    return "DECRYPTION_ERROR"
            else:
                return message_bytes.decode('utf-8')
        except:
            return None  # Connection lost

    def handle_incoming_messages(self, peer_socket):
        while self.is_running:
            try:
                message = self._receive_message(peer_socket)
                if message == "DECRYPTION_ERROR":
                    peer_socket.close()
                    break

                if message:
                    if message.startswith("PEER_USERNAME:"):
                        self.peer_username = message.split(":", 1)[1]
                        self.is_connected = True
                        if self.reconnecting:
                            print(f"\nuser {self.peer_username} reconnected [cite: 22]")
                            self.reconnecting = False
                            for buffered_msg in self.message_buffer:
                                self._send_message(peer_socket, buffered_msg)
                            self.message_buffer.clear()
                        else:
                            print(f"\nSuccessfully connected to {self.peer_username}!")
                            print("You can now start chatting. Type 'exit' to end the session.")
                    elif message == "CMD_GETINFO":
                        info_str = (f"name: {self.user_data['firstname']} {self.user_data['lastname']}\n"
                                    f"username: {self.user_data['username']}\n"
                                    f"ip: {self.sock.getsockname()[0]}\n"
                                    f"port: {self.sock.getsockname()[1]}")
                        self._send_message(peer_socket, f"CMD_INFO_RESPONSE:{info_str}")
                    elif message.startswith("CMD_INFO_RESPONSE:"):
                        print("\n--- Peer Information ---")
                        print(message.split(":", 1)[1])
                        print("------------------------")
                    else:
                        print(f"\r{message}")
                        self.chat_history.append(f"{message}\n")
                else:
                    if self.is_running:
                        self.handle_disconnection(peer_socket)
                    break  
            except Exception as e:
                if self.is_running:
                    self.handle_disconnection(peer_socket)
                break
        peer_socket.close()

    def handle_disconnection(self, peer_socket):
        self.is_connected = False
        self.reconnecting = True
        peer_socket.close()  # Close the old socket
        print(f"\nuser {self.peer_username} disconnected [cite: 22]")
        print(f"Waiting for user to reconnect... (Timeout: {RECONNECT_TIMEOUT} seconds)")

    def send_messages(self, peer_socket):
        my_username = self.user_data['username']

        self._send_message(peer_socket, f"PEER_USERNAME:{my_username}")
        self.is_connected = True

        while self.is_running:
            try:
                message = input()
                if not self.is_running:
                    break

                if message:
                    if message.lower() == 'exit':
                        self.handle_exit()
                        break

                    if not self.is_connected and self.reconnecting:
                        print("(User is disconnected. Message will be sent upon reconnection.)")
                        self.message_buffer.append(f"[{my_username}]: {message}")
                        continue

                    if message.lower() == 'save':
                        save_chat_history(my_username, self.chat_history)
                        continue
                    elif message.lower() == 'getinfo':
                        self._send_message(peer_socket, "CMD_GETINFO")
                        continue

                    full_message = f"[{my_username}]: {message}"
                    print(f"\r[{my_username}]: {message}") 
                    self.chat_history.append(f"{full_message}\n")
                    self._send_message(peer_socket, full_message)
            except (EOFError, KeyboardInterrupt):
                self.handle_exit()
                break
            except Exception as e:
                print(f"An error occurred while sending: {e}")
                self.handle_exit()
                break

    def handle_exit(self):
        self.is_running = False
        if self.chat_history:
            save = input("Do you want to save the chat history before exiting? (yes/no): ").lower()
            if save == 'yes':
                save_chat_history(self.user_data['username'], self.chat_history)
        print("Closing application...")
        time.sleep(1)
        # Force exit to stop all threads
        os._exit(0)

    def listen(self, host, port):
        """Acts as the listener (server) waiting for a connection. [cite: 14]"""
        self.sock.bind((host, port))
        self.sock.listen(1)
        print(f"Listening for connections on {host}:{port}...")

        reconnection_socket = None
        while self.is_running:
            try:

                peer_socket, peer_address = self.sock.accept()

                if self.reconnecting:
                    print(f"Reconnection attempt from {peer_address}...")
                    reconnection_socket = peer_socket
                    self.is_connected = True
                    threading.Thread(target=self.handle_incoming_messages, args=(reconnection_socket,),
                                     daemon=True).start()
                else:
                    print(f"Accepted connection from {peer_address}")
                    self.is_connected = True

                    recv_thread = threading.Thread(target=self.handle_incoming_messages, args=(peer_socket,),
                                                   daemon=True)
                    send_thread = threading.Thread(target=self.send_messages, args=(peer_socket,), daemon=True)
                    recv_thread.start()
                    send_thread.start()
                    
                    recv_thread.join()
                    send_thread.join()
                    break  # Exit listen loop after chat ends

            except KeyboardInterrupt:
                self.handle_exit()
                break
            except Exception as e:
                print(f"Listener error: {e}")
                break
        self.sock.close()

    def connect(self, host, port):
        try:
            self.sock.connect((host, port))
            print(f"Connected to {host}:{port}. Waiting for peer to send username...")
            self.is_connected = True

            # Start threads for bi-directional communication
            recv_thread = threading.Thread(target=self.handle_incoming_messages, args=(self.sock,), daemon=True)
            send_thread = threading.Thread(target=self.send_messages, args=(self.sock,), daemon=True)

            recv_thread.start()
            send_thread.start()

            recv_thread.join()
            send_thread.join()

        except ConnectionRefusedError:
            print("Connection refused. Make sure the listener is running and the address is correct.")
        except KeyboardInterrupt:
            self.handle_exit()
        except Exception as e:
            print(f"Connection error: {e}")
        finally:
            self.sock.close()

def main():
    user_data = load_user_info()
    if not user_data:
        user_data = prompt_for_user_info()

    print("\n--- Your Profile ---")
    print(f"Name: {user_data['firstname']} {user_data['lastname']}")
    print(f"Username: {user_data['username']}")
    print("--------------------")
    print("Type 'edit' to change your profile, or press Enter to continue.")

    if input("> ").lower() == 'edit':
        user_data = edit_user_info(user_data)

    use_encryption = input("Enable end-to-end encryption? (yes/no): ").lower() == 'yes'
    encryption_key = None
    if use_encryption:
        print("\n--- End-to-End Encryption ---")
        print("To connect, both users must use the EXACT same secret key.")
        encryption_key = input("Enter a shared secret key for AES-256 encryption: ")
        if len(encryption_key.encode('utf-8')) > 32:
            print("Warning: Key is long. It will be truncated for Fernet.")

        import base64
        padded_key = encryption_key.ljust(32)[:32]
        encryption_key = base64.urlsafe_b64encode(padded_key.encode())

    client = P2PClient(user_data, encryption_key)

    while True:
        role = input("Choose your role: 'listen' or 'connect': ").lower()
        if role in ['listen', 'connect']:
            break
        print("Invalid role. Please type 'listen' or 'connect'.")

    if role == 'listen':
        host = '0.0.0.0'  # Listen on all available network interfaces
        port = int(input("Enter the port number to listen on (e.g., 9999): "))
        client.listen(host, port)
    elif role == 'connect':
        host = input("Enter the listener's IP address: ")
        port = int(input("Enter the listener's port number: "))
        client.connect(host, port)


if __name__ == "__main__":
    main()
