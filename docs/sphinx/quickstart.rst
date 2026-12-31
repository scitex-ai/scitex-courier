Quick start
===========

.. code-block:: bash

   # each device, once: the private key stays there, the public key goes to the others
   scitex-courier create-device sender.pem --public sender.pub
   scitex-courier create-device a.pem --public a.pub

   # the sender
   scitex-courier seal-file movie.mp4 --relay to-relays --side side \
       --messages messages --sender sender.pem --device a=a.pub

   # the receiver, when the message and the folder side have arrived
   scitex-courier fetch-pieces messages/a.json --device a --key a.pem --sender sender.pub \
       --source http://relay-1:8000/pieces --source http://relay-2:8000/pieces --relay from-relays
   scitex-courier restore-file messages/a.json --device a --key a.pem \
       --sender sender.pub --relay from-relays --side side --target restored.mp4

Send the folder ``to-relays`` through the relays; any web server that gives out the folder is enough for
``fetch-pieces``. If the pieces come another way, leave that command out. Send ``side`` and ``messages`` another way.

When pieces are missing or damaged, ``restore-file`` prints their names and ends with exit code 3: fetch them
again. Exit code 4 means that the message or the content is not what the sender signed: fetching again does not help.
