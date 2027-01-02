#!/usr/bin/python
# -*- coding: utf-8 -*-

# (c) 2024, Simon Dodsley (simon@everpuredata.com)
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

ANSIBLE_METADATA = {
    "metadata_version": "1.1",
    "status": ["preview"],
    "supported_by": "community",
}

DOCUMENTATION = r"""
---
module: purefb_certs
version_added: '1.4.0'
short_description: Manage FlashBlade SSL Certificates
description:
- Create, delete, import and export FlashBlade SSL Certificates
author:
- Everpure Ansible Team (@sdodsley) <pure-ansible-team@everpuredata.com>
options:
  name:
    description:
    - Name of the SSL Certificate
    - A certificate that lives in a realm is named C(realm::certificate).
    - A realm-scoped administrator must use the realm-qualified name; a bare
      name is not placed in, or resolved to, the administrator's realm.
    - The name of exactly one certificate. A name that holds C(*) or C(,)
      is refused.
    - With I(state=absent) such a name, like an empty one, is the name of
      no certificate. Nothing is deleted and the task reports no change,
      with a warning. A task that removes reads one name with a comma before or
      after it, such as C(name,), as that name, as the array does.
    type: str
    required: true
  state:
    description:
    - Action for the module to perform
    - I(present) will create or import an SSL certificate including self signed certificates
    - I(absent) will delete an existing SSL certificate. It reports no
      change for a certificate that does not exist and takes no notice of
      the options that describe a certificate.
    - I(sign) will construct a Certificate Signing request (CSR) from an existing (self signed) certificate
    - I(export) will export the existing SSL certificate
    - I(import) will import or create a provided certificate.
    - I(sign) and I(export) fail when the certificate does not exist.
    default: present
    choices: [ absent, present, import, export, sign ]
    type: str
  certificate_type:
    description:
    - Type can be I(array) for FlashBlade as server or I(external) for FlashBlade as client (eg access to AD).
    type: str
    choices: [ external, array ]
  certificate:
    aliases: [ contents ]
    type: str
    description:
    - Required for I(import)
    - A valid signed certicate in PEM format (Base64 encoded)
    - Includes the "-----BEGIN CERTIFICATE-----" and "-----END CERTIFICATE-----" lines
    - Does not exceed 3000 characters in length
  intermediate_cert:
    aliases: [ intermeadiate_cert ]
    type: str
    description:
    - Intermeadiate certificate provided by the CA
  key:
    aliases: [ private_key ]
    type: str
    description:
    - Certificates of type I(array) must have a private key
    - If the Certificate Signed Request (CSR) was not constructed on the system
      or the private key has changed since construction of the CSR, provide
      a new private key here
  passphrase:
    type: str
    description:
    - Passphrase if the private key is encrypted
  export_file:
    type: str
    description:
    - Name of file to contain Certificate Signing Request when `status sign`
    - Name of file to export the current SSL Certificate when `status export`
    - File will be overwritten if it already exists
  country:
    type: str
    description:
    - The two-letter ISO code for the country where your organization is located
  province:
    type: str
    description:
    - The full name of the state or province where your organization is located
  locality:
    type: str
    description:
    - The full name of the city where your organization is located
  organization:
    type: str
    description:
    - The full and exact legal name of your organization.
    - The organization name should not be abbreviated and should
      include suffixes such as Inc, Corp, or LLC.
  org_unit:
    type: str
    description:
    - The department within your organization that is managing the certificate
  common_name:
    type: str
    description:
    - The fully qualified domain name (FQDN) of the current system
    - For example, the common name for https://pureblade.example.com is
      pureblade.example.com, or *.example.com for a wildcard certificate
    - This can also be the management IP address of the system or the
      shortname of the current system.
    - Maximum of 64 characters
    - If not provided this will default to the shortname of the system
  email:
    type: str
    description:
    - The email address used to contact your organization
  key_size:
    type: int
    description:
    - The key size in bits if you generate a new private key
    choices: [ 1024, 2048, 4096 ]
  key_algorithm:
    type: str
    description:
    - The key algorithm used to generate the certificate.
    choices: [ rsa, ec, ed448, ed25519 ]
  days:
    type: int
    description:
    - The number of valid days for the self-signed certificate being generated
    - If not specified, the self-signed certificate expires after 3650 days.
  generate:
    default: false
    type: bool
    description:
    - Generate a new private key.
    - If not selected, the certificate will use the existing key
    - Required when changing key-size or key-algorithm
    - On an existing certificate I(state=present) only re-issues the
      certificate when a requested attribute differs from the one on the
      array, or when this option is C(true); otherwise nothing changes.
  subject_alternative_names:
    type: list
    elements: str
    description:
    - The alternative names that are secured by this certificate.
    - Alternative names may be IP addresses, DNS names, or URIs.
    version_added: "1.22.0"
extends_documentation_fragment:
- everpure.flashblade.everpure.fb
"""

EXAMPLES = r"""
- name: Create self-signed SSL certifcate foo
  everpure.flashblade.purefb_certs:
    name: foo
    key_size: 4096
    country: US
    province: FL
    locality: Miami
    organization: "Acme Inc"
    org_unit: "DevOps"
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Create self-signed SSL certificate tls-cert in realm realm1
  everpure.flashblade.purefb_certs:
    name: realm1::tls-cert
    common_name: s3.realm1.example.com
    country: US
    organization: "Acme Inc"
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Delete SSL certificate foo
  everpure.flashblade.purefb_certs:
    name: foo
    state: absent
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Request CSR
  everpure.flashblade.purefb_certs:
    name: foo
    state: sign
    export_file: <filepath>
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Request CSR with updated fields
  everpure.flashblade.purefb_certs:
    name: foo
    state: sign
    export_file: <filepath>
    org_unit: Development
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Regenerate key for self-signed SSL foo
  everpure.flashblade.purefb_certs:
    generate: true
    name: foo
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641

- name: Import SSL Cert foo and Private Key
  everpure.flashblade.purefb_certs:
    state: import
    name: foo
    certificate: "{{lookup('file', 'example.crt') }}"
    key: "{{lookup('file', 'example.key') }}"
    fb_url: 10.10.10.2
    api_token: T-55a68eb5-c785-4720-a2ca-8b03903bf641
"""

RETURN = r"""
"""

HAS_PYPURECLIENT = True
try:
    from pypureclient.flashblade import (
        CertificatePost,
        CertificateSigningRequestPost,
        Reference,
        CertificatePatch,
    )
except ImportError:
    HAS_PYPURECLIENT = False

HAS_PYCOUNTRY = True
try:
    import pycountry
except ImportError:
    HAS_PYCOUNTRY = False

import re
from ansible.module_utils.basic import AnsibleModule
from ansible_collections.everpure.flashblade.plugins.module_utils.purefb import (
    get_system,
    purefb_argument_spec,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.version import (
    LooseVersion,
)
from ansible_collections.everpure.flashblade.plugins.module_utils.common import (
    absent_unless_one_object_name,
    get_error_message,
    get_rest_api_version,
    same_object_name,
)

CERT_TYPE_VERSION = "2.15"
REALM_API_VERSION = "2.19"
CSR_API_VERSION = "2.20"


# module option -> attribute of the Certificate object returned by the array
SUBJECT_FIELDS = {
    "common_name": "common_name",
    "country": "country",
    "email": "email",
    "locality": "locality",
    "organization": "organization",
    "org_unit": "organizational_unit",
    "province": "state",
}
KEY_FIELDS = {
    "key_size": "key_size",
    "key_algorithm": "key_algorithm",
}


def _text_differs(requested, current):
    """Compare PEM text ignoring surrounding whitespace"""
    return (requested or "").strip() != (current or "").strip()


def _realm_of(name):
    """Return the realm of a realm::certificate name, or an empty string."""
    if name and "::" in name:
        return name.rsplit("::", 1)[0]
    return ""


def _absent_unless_one_certificate(module):
    """End a delete of a certificate that no certificate can be.

    No certificate and no realm has a name that is empty or that holds a
    comma, a * or a control character, so a certificate of such a name does
    not exist and there is nothing to delete. The same holds for the realm
    and for the certificate of a name given as realm::certificate: the name
    as a whole can pass although one of the two is empty. Nothing is read
    for this, so the task ends with a warning before the array is
    contacted, in check mode too. A task that does not delete is left to
    _check_name().
    """
    absent_unless_one_object_name(module, ["name"])
    realm, separator, certificate = module.params["name"].rpartition("::")
    if separator:
        absent_unless_one_object_name(
            module, {"realm of name": realm, "certificate of name": certificate}
        )


def _check_name(module):
    """Refuse a name the array reads as a pattern or as a list of names.

    A read matches a * in a name as a pattern and takes a comma as the
    separator of several names, so such a name can address more than one
    certificate while the module looks at the first. No certificate can be
    created under such a name.
    """
    name = module.params["name"]
    if "*" in name or "," in name:
        module.fail_json(
            msg=(
                "Certificate name {0} is not valid. A name cannot hold '*' "
                "or ',': name exactly one certificate."
            ).format(name)
        )


def _cert_exists(module, blade):
    """Return whether the certificate called I(name) exists.

    The array answers a GET for an unknown name with an error ("Certificate
    does not exist."), so only that answer reads as absent. Any other
    failure fails the task with the array's message instead of passing for
    a missing certificate, which would let state=absent report ok and
    state=present attempt a create.

    The array finds a certificate without regard to letter case and to
    white space around the name. A delete goes on with the name as the
    array stores it, so that it removes the certificate the read returned.
    A name the array returns in any other form is not taken over.
    """
    res = blade.get_certificates(names=[module.params["name"]])
    if res.status_code == 200:
        if module.params["state"] == "absent":
            stored = getattr(next(iter(res.items), None), "name", None)
            if isinstance(stored, str) and same_object_name(
                stored, module.params["name"]
            ):
                module.params["name"] = stored
        return True
    error = get_error_message(res)
    if "does not exist" in str(error).lower():
        return False
    module.fail_json(
        msg="Failed to read SSL certificate {0}. Error: {1}".format(
            module.params["name"], error
        )
    )
    return False


def _fail_missing(module):
    """Fail a signing request or an export of a certificate that does not exist.

    Neither can do anything without the certificate, so this is settled
    before the check mode branch and check mode agrees with a real run.
    """
    name = module.params["name"]
    if module.params["state"] == "sign":
        action = "Creating a Certificate Signing Request"
    else:
        action = "Exporting Certificate"
    hint = ""
    if not _realm_of(name):
        hint = " A certificate that lives in a realm is named realm::certificate."
    module.fail_json(
        msg="{0} failed. Error: Certificate {1} does not exist.{2}".format(
            action, name, hint
        )
    )


def _check_realm(module, blade, api_version):
    """Fail a check mode run that would create a certificate in an unusable realm.

    The array refuses to create a certificate in a realm that does not
    exist, that the caller is not allowed to see or that has been destroyed.
    A real run gets that answer from the create itself; check mode sends
    nothing, so it reads the realm instead of reporting a change the real
    run cannot make. Only a definite answer fails the module.
    """
    name = module.params["name"]
    realm = _realm_of(name)
    if not realm or LooseVersion(REALM_API_VERSION) > LooseVersion(api_version):
        return
    res = blade.get_realms(names=[realm])
    if res.status_code == 200:
        items = list(res.items)
        if not items:
            # a realm outside the scope of the caller is listed as nothing
            error = "Realm does not exist."
        elif getattr(items[0], "destroyed", False):
            error = "Realm has been destroyed."
        else:
            return
    else:
        error = get_error_message(res)
        if "does not exist" not in str(error).lower():
            return
    module.fail_json(
        msg="Creating SSL certificate {0} failed. Error: {1}".format(name, error)
    )


def _check_signable(module, blade):
    """Fail a check mode signing request for a certificate of type external.

    The array creates a signing request only from a certificate of type
    array. A real run gets that answer from the array; check mode sends
    nothing, so it reads the type of the certificate instead.
    """
    if getattr(get_cert(module, blade), "certificate_type", None) == "external":
        module.fail_json(
            msg=(
                "Creating a Certificate Signing Request for {0} failed. Error: "
                "Certificate signing request is only supported for array-type "
                "certificates."
            ).format(module.params["name"])
        )


def get_cert(module, blade):
    """Return the existing certificate object"""
    res = blade.get_certificates(names=[module.params["name"]])
    if res.status_code != 200:
        module.fail_json(
            msg="Failed to read SSL certificate {0}. Error: {1}".format(
                module.params["name"], get_error_message(res)
            )
        )
    return list(res.items)[0]


def cert_changes(module, current):
    """Return the names of the options whose requested value differs
    from the existing certificate.

    Options that were not given (None) are never a difference. ``days``
    cannot be read back from the array so it never triggers a change on
    its own; it is only sent along with a regeneration.
    """
    changes = []
    if module.params["certificate"] is not None and _text_differs(
        module.params["certificate"], getattr(current, "certificate", None)
    ):
        changes.append("certificate")
    if module.params["intermediate_cert"] is not None and _text_differs(
        module.params["intermediate_cert"],
        getattr(current, "intermediate_certificate", None),
    ):
        changes.append("intermediate_cert")
    for option, attribute in SUBJECT_FIELDS.items():
        if module.params[option] is not None and module.params[option] != getattr(
            current, attribute, None
        ):
            changes.append(option)
    for option, attribute in KEY_FIELDS.items():
        if module.params[option] is not None and module.params[option] != getattr(
            current, attribute, None
        ):
            changes.append(option)
    if module.params["subject_alternative_names"] is not None:
        current_sans = getattr(current, "subject_alternative_names", None) or []
        if sorted(module.params["subject_alternative_names"]) != sorted(current_sans):
            changes.append("subject_alternative_names")
    return changes


def update_cert(module, blade):
    """Update existing SSL Certificate

    Only patch when a requested attribute differs from the certificate on
    the array, or when ``generate`` asks for a new private key. The key
    parameters (``key_size``, ``key_algorithm``) are only ever sent together
    with ``generate_new_key=true`` because the array rejects them otherwise.
    """
    api_versions = get_rest_api_version(blade)
    current = get_cert(module, blade)
    changes = cert_changes(module, current)
    generate = bool(module.params["generate"])

    if LooseVersion(CSR_API_VERSION) <= LooseVersion(api_versions):
        key_changes = [option for option in changes if option in KEY_FIELDS]
        if key_changes and not generate:
            module.fail_json(
                msg=(
                    "{0} differ(s) from the existing certificate {1}. "
                    "Set generate: true to regenerate the private key."
                ).format(", ".join(key_changes), module.params["name"])
            )
        changed = bool(changes or generate)
        if changed and not module.check_mode:
            patch_kwargs = dict(
                certificate=module.params["certificate"],
                intermediate_certificate=module.params["intermediate_cert"],
                private_key=module.params["key"],
                passphrase=module.params["passphrase"],
                common_name=module.params["common_name"],
                country=module.params["country"],
                email=module.params["email"],
                locality=module.params["locality"],
                organization=module.params["organization"],
                organizational_unit=module.params["org_unit"],
                state=module.params["province"],
                days=module.params["days"],
                subject_alternative_names=module.params["subject_alternative_names"],
            )
            if generate:
                patch_kwargs["key_size"] = module.params["key_size"]
                patch_kwargs["key_algorithm"] = module.params["key_algorithm"]
            res = blade.patch_certificates(
                names=[module.params["name"]],
                generate_new_key=True if generate else None,
                certificate=CertificatePatch(**patch_kwargs),
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Updating existing SSL certificate {0} failed. Error: {1}".format(
                        module.params["name"],
                        get_error_message(res),
                    )
                )
    else:
        changed = bool("certificate" in changes or "intermediate_cert" in changes)
        if changed and not module.check_mode:
            certificate = CertificatePatch(
                certificate=module.params["certificate"],
                intermediate_certificate=module.params["intermediate_cert"],
                private_key=module.params["key"],
                passphrase=module.params["passphrase"],
            )
            res = blade.patch_certificates(
                names=[module.params["name"]], certificate=certificate
            )
            if res.status_code != 200:
                module.fail_json(
                    msg="Updating existing SSL certificate {0} failed. Error: {1}".format(
                        module.params["name"], get_error_message(res)
                    )
                )
    module.exit_json(changed=changed)


def create_cert(module, blade):
    # let the rest-api itself deal with errors
    changed = True
    api_versions = get_rest_api_version(blade)
    if LooseVersion(CSR_API_VERSION) <= LooseVersion(api_versions):
        certificate = CertificatePost(
            certificate_type=module.params["certificate_type"],
            certificate=module.params["certificate"],
            intermediate_certificate=module.params["intermediate_cert"],
            private_key=module.params["key"],
            passphrase=module.params["passphrase"],
            common_name=module.params["common_name"],
            country=module.params["country"],
            email=module.params["email"],
            key_size=module.params["key_size"],
            key_algorithm=module.params["key_algorithm"],
            locality=module.params["locality"],
            organization=module.params["organization"],
            organizational_unit=module.params["org_unit"],
            state=module.params["province"],
            days=module.params["days"],
            subject_alternative_names=module.params["subject_alternative_names"],
        )
    else:
        if LooseVersion(CERT_TYPE_VERSION) <= LooseVersion(api_versions):
            certificate = CertificatePost(
                certificate_type=module.params["certificate_type"],
                certificate=module.params["certificate"],
                intermediate_certificate=module.params["intermediate_cert"],
                private_key=module.params["key"],
                passphrase=module.params["passphrase"],
            )
        else:
            certificate = CertificatePost(
                certificate=module.params["certificate"],
                intermediate_certificate=module.params["intermediate_cert"],
                private_key=module.params["key"],
                passphrase=module.params["passphrase"],
            )

    if not module.check_mode:
        res = blade.post_certificates(
            names=[module.params["name"]], certificate=certificate
        )
        if res.status_code != 200:
            module.fail_json(
                msg="Creating SSL certificate {0} failed. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )

    module.exit_json(changed=changed)


def delete_cert(module, blade):
    changed = True
    # the array matches names without regard to case and ignores white
    # space around a name
    if module.params["name"].strip().lower() == "global":
        module.fail_json(msg="Global certificate cannot be deleted")
    if not module.check_mode:
        res = blade.delete_certificates(names=[module.params["name"]])
        if res.status_code != 200:
            module.fail_json(
                msg="Failed to delete {0} SSL certificate. Error: {1}".format(
                    module.params["name"], get_error_message(res)
                )
            )
    module.exit_json(changed=changed)


def export_cert(module, blade):
    """Export current SSL certificate"""
    changed = True
    if not module.check_mode:
        ssl = blade.get_certificates(names=[module.params["name"]])
        if ssl.status_code != 200:
            module.fail_json(
                msg="Exporting Certificate failed. Error: {0}".format(
                    get_error_message(ssl)
                )
            )
        with open(module.params["export_file"], "w", encoding="utf-8") as ssl_file:
            ssl_file.write(list(ssl.items)[0].certificate)
    module.exit_json(changed=changed)


def create_csr(module, blade):
    """Construct a Certificate Signing Request

    Output the result to a specified file
    """
    changed = True
    if not module.check_mode:
        certificate = CertificateSigningRequestPost(
            certificate=Reference(name=module.params["name"]),
            common_name=module.params["common_name"],
            country=module.params["country"],
            email=module.params["email"],
            locality=module.params["locality"],
            organization=module.params["organization"],
            organizational_unit=module.params["org_unit"],
            state=module.params["province"],
            subject_alternative_names=module.params["subject_alternative_names"],
        )
        res = blade.post_certificates_certificate_signing_requests(
            certificate=certificate
        )
        if res.status_code != 200:
            module.fail_json(
                msg=(
                    "Creating a Certificate Signing Request for {0} failed. "
                    "Error: {1}"
                ).format(module.params["name"], get_error_message(res))
            )
        csr = list(res.items)[0].certificate_signing_request
        with open(module.params["export_file"], "w", encoding="utf-8") as csr_file:
            csr_file.write(csr)
    module.exit_json(changed=changed)


def main():
    # Do not set defaults, if you do you will have to craft each call to make sure
    # you are not trying to write values that are read-only given the other parameters
    # Exceptions: state, you must want to do some action
    #
    argument_spec = purefb_argument_spec()
    argument_spec.update(
        dict(
            state=dict(
                type="str",
                default="present",
                choices=["absent", "present", "import", "export", "sign"],
            ),
            generate=dict(type="bool", default=False),
            name=dict(type="str", required=True),
            certificate_type=dict(type="str", choices=["external", "array"]),
            country=dict(type="str"),
            province=dict(type="str"),
            locality=dict(type="str"),
            organization=dict(type="str"),
            org_unit=dict(type="str"),
            common_name=dict(type="str"),
            email=dict(type="str"),
            key_size=dict(type="int", choices=[1024, 2048, 4096]),
            certificate=dict(type="str", no_log=True, aliases=["contents"]),
            intermediate_cert=dict(
                type="str", no_log=True, aliases=["intermeadiate_cert"]
            ),
            key=dict(type="str", no_log=True, aliases=["private_key"]),
            export_file=dict(type="str"),
            passphrase=dict(type="str", no_log=True),
            days=dict(type="int"),
            key_algorithm=dict(type="str", choices=["rsa", "ec", "ed448", "ed25519"]),
            subject_alternative_names=dict(type="list", elements="str"),
        )
    )

    mutually_exclusive = [["certificate", "key_size"]]
    required_if = [
        ["state", "import", ["certificate"]],
        ["state", "export", ["export_file"]],
        ["state", "sign", ["export_file"]],
    ]

    module = AnsibleModule(
        argument_spec,
        mutually_exclusive=mutually_exclusive,
        required_if=required_if,
        supports_check_mode=True,
    )

    if not HAS_PYPURECLIENT:
        module.fail_json(msg="py-pure-client sdk is required for this module")

    state = module.params["state"]
    # A delete of a name that no certificate can have has nothing to
    # delete. That is settled before the array is contacted.
    _absent_unless_one_certificate(module)

    # A delete uses neither the country nor the e-mail address of a
    # certificate, so it does not need pycountry and judges neither.
    if not HAS_PYCOUNTRY and state != "absent":
        module.fail_json(msg="pycountry sdk is required for this module")

    _check_name(module)

    email_pattern = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
    blade = get_system(module)
    api_versions = get_rest_api_version(blade)

    if state != "absent" and module.params["email"]:
        if not re.search(email_pattern, module.params["email"]):
            module.fail_json(
                msg="Email {0} is not valid".format(module.params["email"])
            )
    if state != "absent" and module.params["country"]:
        if len(module.params["country"]) != 2:
            module.fail_json(msg="Country must be a two-letter country (ISO) code")
        if not pycountry.countries.get(alpha_2=module.params["country"].upper()):
            module.fail_json(
                msg="Country code {0} is not an assigned ISO 3166-1 code".format(
                    module.params["country"].upper()
                )
            )

    if not module.params["certificate_type"]:
        if module.params["key"] or not module.params["certificate"]:
            module.params["certificate_type"] = "array"
        else:
            module.params["certificate_type"] = "external"

    certificate_type = module.params["certificate_type"]

    if state == "sign" and LooseVersion(CSR_API_VERSION) > LooseVersion(api_versions):
        module.fail_json(msg="Purity//FB 4.6.3+ is required for CSRs")

    exists = _cert_exists(module, blade)

    if not exists and state in ("sign", "export"):
        _fail_missing(module)
    if module.check_mode:
        if not exists and state in ("present", "import"):
            _check_realm(module, blade, api_versions)
        elif state == "sign":
            _check_signable(module, blade)

    if not exists and state == "present":
        create_cert(module, blade)
    elif exists and state == "present":
        update_cert(module, blade)
    elif state == "sign":
        create_csr(module, blade)
    elif not exists and state == "import":
        create_cert(module, blade)
    elif exists and state == "import" and certificate_type == "external":
        module.fail_json(msg="External Certificates cannot be reimported")
    elif exists and state == "import":
        update_cert(module, blade)
    elif state == "export":
        export_cert(module, blade)
    elif exists and state == "absent":
        delete_cert(module, blade)

    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
