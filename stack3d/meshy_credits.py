"""Conservative Meshy live credit quotes for known input variants only.

No account identifiers are retained. Unknown fields/prices/plan changes fail closed.
"""

def structured(result):
    data=result.get("structuredContent")
    if result.get("isError") or not isinstance(data,dict):
        raise ValueError("Missing authenticated structured response")
    return data

def nonnegative_int(value):
    if type(value) is not int or value<0:
        raise ValueError("Missing or invalid credit price")
    return value

def account_projection(result):
    data=structured(result)
    return {k:data[k] for k in ("tier","entitlements") if k in data}

def quote(tool,args,account,balance):
    a=structured(account); b=structured(balance)
    if a.get("tier")!="free" or b.get("downloads",{}).get("plan")!="free":
        raise ValueError("Both account and balance must confirm Free plan")
    available=nonnegative_int(b.get("balance"))
    ent=a.get("entitlements",{})
    prices=b.get("prices",{})
    # Default quote only where the pricing contract explicitly covers the variant.
    # Unrecognized request fields remain manual; no optimistic estimates.
    if tool in {"text_to_3d_preview","image_to_3d"}:
        allowed={"prompt","image_url","ai_model","geometry_resolution","should_texture"}
        if set(args)-allowed:
            raise ValueError("Unknown price-sensitive argument; use manual quote")
        if tool=="text_to_3d_preview" and "should_texture" in args:
            raise ValueError("Unknown preview pricing variant")
        if args.get("geometry_resolution","standard")!="standard" or "standard" not in ent.get("geometry_resolutions",[]):
            raise ValueError("Only entitled standard geometry is automatically quoted")
        if "should_texture" in args and type(args["should_texture"]) is not bool:
            raise ValueError("Unknown texture option")
        model=args.get("ai_model","latest")
        geom=nonnegative_int(prices.get("geometry",{}).get(model))
        if tool=="text_to_3d_preview":
            cost=geom
        elif args.get("should_texture",True) is False:
            cost=geom
        else:
            textures=prices.get("texture",{})
            # Published contract bills the 2k texture equally across models.
            if not isinstance(textures,dict) or not textures or not all(isinstance(t,dict) for t in textures.values()):
                raise ValueError("Invalid live texture price table")
            values={nonnegative_int(t.get("2k")) for t in textures.values()}
            if len(values)!=1:
                raise ValueError("Texture prices disagree; no safe automatic quote")
            cost=geom+values.pop()
    elif tool=="text_to_3d_refine" and set(args)<= {"task_id","preview_task_id","texture_resolution"}:
        if args.get("texture_resolution","2k")!="2k":
            raise ValueError("Only 2k refinement is automatically quoted")
        cost=nonnegative_int(prices.get("text_to_3d_refine"))
    elif tool=="check_rigging" and set(args)<= {"task_id","model_id"}:
        cost=nonnegative_int(b.get("other_prices",{}).get("check_rigging"))
    else:
        raise ValueError("Operation has no verified automatic price rule")
    if cost>available:
        raise ValueError("Insufficient current free credits")
    return cost,available
