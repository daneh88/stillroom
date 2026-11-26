# Desktop API

All identifiers named id are positive integers. All lists below are arrays unless an object is specified. Files remain addressable by distinct ids even when contents match.

| Method | Parameters | Result |
| --- | --- | --- |
| status | {} | {total, roots:[{id,path,mode,destination}], job:{state,phase,done,total,errors,message}, people, exact, similar} |
| import | {path,mode:"index" or "copy",destination?:string} | {ok:true} queues job |
| remove_root | {id} | {ok:true} stops tracking a source and preserves files on disk and overlapping sources |
| rescan / pause / resume | {} | {ok:true} |
| photos | {query?:string,folder?:string,person?:id,offset?:int,limit?:int,order?:"newest" or "oldest"} | {items:[Photo], total} |
| photo | {id} | Photo plus prepared preview |
| folders | {} | [{path,count}] representing actual directories containing indexed photos |
| duplicates | {kind:"exact" or "similar",offset?:int,limit?:int} | {items:[{a:Photo,b:Photo}],total} |
| keep_both | {a:id,b:id} | {ok:true} marks a reviewed pair |
| recycle | {id,keepId} | {ok:true} after confirming both file identities and selected pair |
| people | {} | [{id,name,faceId,count}] where name may be empty |
| person_faces | {id} | [{id,photoId}] |
| name_person | {id,name} | {ok:true} |
| merge_people | {sourceId,targetId} | {ok:true} |
| split_face | {faceId} | {ok:true} assigns the face to a new unnamed group |

Photo = {id,name,path,folder,captured,width,height,bytes,format}. Captured is ISO local date/time. Job states idle, running, paused, error. Errors is a cumulative number for the current/last job. SQLite and all annotations live under application data. Frontend search supports words in names/paths or assigned person names. Media helper returns a local protocol URL with an optional revision query.
