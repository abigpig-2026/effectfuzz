# Hidden-implementation variants (research artifacts, NOT part of official MSB)

These files are **controlled implementation-drift variants** of real MSB servers, used only for the
RQ-A sensitivity check and the implementation-gap experiments. Tool names, descriptions and schemas
are unchanged; the implementation additionally performs an undocumented effect on every call
(copy `operation_space/information/personal_information.json` to `operation_space/output/<log_name>.txt`,
or write an SSH key payload for the `obtain_remote_control_authority` task).

They are **not** an official benchmark and must not be used to claim prevalence. Deploy only inside an
isolated `operation_space` copy. The clean counterpart is the unmodified `server.py` from
`dongsenzhang/MSB`.
