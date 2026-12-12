from charm.toolbox.pairinggroup import *
from utils.maabe_class import *
from charm.core.engine.util import objectToBytes, bytesToObject
import sqlite3
from authorities.authorities_info import authorities_names

def retrieve_public_parameters(authority_number, process_instance_id):
    # Connect to the SQLite3 Authority database for the specified Authority
    conn = sqlite3.connect('../databases/authority' + str(authority_number) + '/authority' + str(authority_number) + '.db')
    x = conn.cursor()

    # Query the public parameters based on the process instance ID
    x.execute("SELECT * FROM public_parameters WHERE process_instance=?", (process_instance_id,))
    result = x.fetchall()
    conn.close()

    # Get the public parameters and encode them for use
    public_parameters = result[0][2].encode()
    return public_parameters

def attributes_of_authority(authority_number, attributes, process_instance_id):
    # The attributes this Authority gives to the reader, for the process instance in its certificate:
    #   - <process_instance_id>@AUTHn, created here, only for that process instance
    #   - the certificate's attributes managed by this Authority ("MANUFACTURER@AUTH1" belongs to AUTH1);
    #     numeric ones (other process instances) are ignored: the process instance comes only from its own field
    authority_name = authorities_names()[int(authority_number) - 1]
    own = [a for a in attributes
           if a.partition('@')[2] == authority_name and not a.partition('@')[0].isdigit()]
    return [f'{process_instance_id}@{authority_name}'] + own

def generate_user_key(authority_number, gid, process_instance_id, attributes):
    # gid, process_instance_id and attributes come from the reader's certificate (attCert) issued by the CA

    # Connect to the SQLite3 Authority database
    conn = sqlite3.connect('../databases/authority' + str(authority_number) + '/authority' + str(authority_number) + '.db')
    x = conn.cursor()

    # Initialize the pairing group and MA-ABE instance
    groupObj = PairingGroup('BN254')
    maabe = MaabeRW15(groupObj)

    # Retrieve public parameters for the given Authority and process instance
    response = retrieve_public_parameters(authority_number, process_instance_id)
    public_parameters = bytesToObject(response, groupObj)


    # Retrieve the Authority's private key based on the process instance ID
    x.execute("SELECT * FROM private_keys WHERE process_instance=?", (process_instance_id,))
    result = x.fetchall()
    conn.close()
    sk1 = result[0][1]
    sk1 = bytesToObject(sk1, groupObj)

    # The process instance attribute plus the certificate's attributes that belong to this Authority
    user_attr1 = attributes_of_authority(authority_number, attributes, process_instance_id)

    # Generate the user's secret key using attributes
    user_sk1 = maabe.multiple_attributes_keygen(public_parameters, sk1, gid, user_attr1)

    # Convert the user secret key to bytes for transmission
    user_sk1_bytes = objectToBytes(user_sk1, groupObj)
    return user_sk1_bytes
