"""Canonical persistence with reversible, compact historical selection patches."""

import hashlib

from candlelab.domain.analysis import AnalysisRequest
from candlelab.domain.indicators.runtime import resolve_indicator


VERSION = "INDICATOR_SELECTION_NORMALIZATION@1"


def checksum(text):
    return hashlib.sha256(text.encode()).hexdigest()


def replacement(identifier, parameters):
    from candlelab.domain.indicators.aliases import canonical_reference

    return canonical_reference(identifier, parameters)


def normalize_request(request):
    selections, patches, canonical_patches = [], [], []
    for old in request.indicators:
        identifier, parameters = replacement(old.indicator_id, old.parameters)
        if identifier == old.indicator_id:
            selections.append(old.model_dump())
            continue
        old_spec, _ = resolve_indicator(old.indicator_id, old.parameters)
        outputs = old.outputs if old.outputs is not None else list(old_spec.outputs)
        new = type(old).model_validate(
            dict(
                key=old.key,
                indicator_id=identifier,
                parameters=parameters,
                outputs=outputs,
            )
        )
        selections.append(new.model_dump())
        canonical_patches.append(
            dict(
                key=new.key,
                indicator_id=new.indicator_id,
                parameter_keys=list(new.parameters),
                parameter_overrides={
                    key: value
                    for key, value in new.parameters.items()
                    if key not in old.parameters or old.parameters[key] != value
                },
                outputs=new.outputs,
            )
        )
        patches.append(
            dict(
                key=old.key,
                indicator_id=old.indicator_id,
                parameter_keys=list(old.parameters),
                parameter_overrides={
                    key: value
                    for key, value in old.parameters.items()
                    if key not in new.parameters or new.parameters[key] != value
                },
                outputs=old.outputs,
            )
        )
    if not patches:
        return request, None
    canonical = type(request).model_validate(dict(request.model_dump(), indicators=selections))
    record = dict(
        version=VERSION,
        original_parameters_sha256=checksum(request.model_dump_json()),
        canonical_parameters_sha256=checksum(canonical.model_dump_json()),
        canonical_indicator_ids=sorted({item.indicator_id for item in canonical.indicators}),
        original_selection_patches=patches,
        canonical_selection_patches=canonical_patches,
    )
    return canonical, record


def apply_patches(request, record, patches_key, source_hash, target_hash):
    if record["version"] != VERSION or checksum(request.model_dump_json()) != record[source_hash]:
        raise ValueError("Snapshot divergente da proveniência.")
    patches = {patch["key"]: patch for patch in record[patches_key]}
    data = request.model_dump()
    for item in data["indicators"]:
        patch = patches.get(item["key"])
        if patch is None:
            continue
        values = dict(item["parameters"], **patch["parameter_overrides"])
        item["indicator_id"] = patch["indicator_id"]
        item["parameters"] = {key: values[key] for key in patch["parameter_keys"]}
        if patch["outputs"] is None:
            item.pop("outputs", None)
        else:
            item["outputs"] = patch["outputs"]
    result = AnalysisRequest.model_validate(data)
    if checksum(result.model_dump_json()) != record[target_hash]:
        raise ValueError("Snapshot reconstruído divergente da proveniência.")
    return result


def restore_request(canonical, record):
    return apply_patches(
        canonical,
        record,
        "original_selection_patches",
        "canonical_parameters_sha256",
        "original_parameters_sha256",
    )


def project_request(original, record):
    return apply_patches(
        original,
        record,
        "canonical_selection_patches",
        "original_parameters_sha256",
        "canonical_parameters_sha256",
    )


def normalize_parameters(parameters):
    request = AnalysisRequest.model_validate_json(parameters["indicators_json"])
    canonical, record = normalize_request(request)
    return {"indicators_json": canonical.model_dump_json()}, record
