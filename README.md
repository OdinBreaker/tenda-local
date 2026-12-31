<img src="icon.png" width="96" alt="Tenda Local icon">

# Tenda Local

A Home Assistant integration for Tenda mesh routers. It talks straight to the main router over your own network. No Tenda account, no cloud.

Written against the web page of a **Mesh21XEP** (firmware V16.03.40). Other models that use the same page may work.

## What you get

- For each router: online or not, how it's linked (cable or Wi-Fi band), and a list of the devices on it with speed, signal and time connected
- For the mesh: internet status, number of devices, and the reserved addresses
- Actions: `tenda_local.add_reservation`, `tenda_local.remove_reservation`, `tenda_local.restart_router`

The actions do nothing until you turn on **Allow changes** in the integration's settings.

## Good to know

- The router locks its login after a few wrong passwords. This tries a refused password once, then asks you for a new one.
- The router allows few logins at a time, so having its web page open can interrupt readings for a moment.
- Saving a reservation replaces the router's whole list, so the list is read just before, and checked after, every change.
- A new address takes effect the next time the device connects.

## Credits

The login handling follows [RemyRoux/ha-tenda-mesh](https://github.com/RemyRoux/ha-tenda-mesh). The restart request was learned from [bigmoby/tenda_mesh_for_homeassistant](https://github.com/bigmoby/tenda_mesh_for_homeassistant). Both are MIT licensed. Not connected with Tenda.
