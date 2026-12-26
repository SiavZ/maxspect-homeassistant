---
name: New device support
about: Help add support for a Maxspect device not yet confirmed working
title: "[Device] <your device model here>"
labels: new-device
assignees: ''
---

## Device information

**Model name:** <!-- e.g. Maxspect LED L165 -->
**Device type:** <!-- Pump / LED light / Aquarium controller -->
**Gizwits product key:** <!-- shown in the debug log during setup, if the integration does not know it — see below -->

## How to find your product key

Enable debug logging in Home Assistant (`configuration.yaml`):

```yaml
logger:
  default: warning
  logs:
    custom_components.maxspect: debug
```

Restart HA and add the integration: enter your app login and go on until the form shows your devices or an error.
Then go to **Settings → System → Logs**. Look for a line like:

```
Cloud account has 1 devices. Unknown product keys: ['<YOUR_KEY_HERE>']
```

An empty list (`[]`) means that the integration knows the product keys of all devices on the account.

## Setup result

- [ ] Device was found during setup
- [ ] Entities appeared in Home Assistant
- [ ] On/Off control worked
- [ ] State updates reflected correctly

## Debug log

Paste the relevant section of your debug log here (from HA startup through at least one on/off action).
Remove your email address, IP addresses and device ids first:

<details>
<summary>Debug log</summary>

```
paste log here
```

</details>

## Additional context

<!-- Anything else that might help: firmware version, region, Syna-G+ app version, etc. -->
